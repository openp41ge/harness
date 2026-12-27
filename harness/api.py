"""The config API, as Kubernetes' control plane (the user's direction, 2026-12-25; the plan is
plans/2026-12-25-config-api.md): other projects apply their sets' manifests (harness/manifests.py)
and send their tool servers' credentials, and apply them again if the harness is replaced. Each
project's repo is the source; the harness keeps only what was applied, its config.

All of it is under /apis/harness.openp41ge.dev/v1, on the local network only: the panel passes
it on from its HTTPS port (harness/panel/app.py), slowing down wrong tokens, and the manager serves
it here, on the panel's network alone. Every call carries a bearer token:

- a set's token (the user's choice, 2026-12-25: a token per set, as a Kubernetes namespace)
  reaches its own set only, never another's, the policies or the harness's settings;
- the admin token makes and removes sets and issues and revokes their tokens, and can do whatever
  a set's token can (the deployment's own client uses it: deploy/submit.sh). The manager makes it
  the first time it starts and the deployment reads it over SSH, so nobody places it (the user's
  rule, 2026-12-25: nothing by hand). It's never given to a project.

Only hashes of sets' tokens are kept. Secrets are write-only (the user's choice, 2026-12-25, as
Kubernetes' Secrets): the API says only whether each is there and since when. Every apply is
committed to the config's history with who applied it; secrets never are. Every change is logged,
without values.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets as random
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import config as configuration
from . import manifests
from .config import NAME, ConfigError
from .submit import commit, current_files

log = logging.getLogger("harness.api")

PREFIX = "/apis/harness.openp41ge.dev/v1"
SET_TOKEN = re.compile(r"^hst_([0-9a-f]{8})_[A-Za-z0-9_-]{32,}$")
MAX_MANIFESTS = 1024 * 1024
MAX_SECRET = 64 * 1024
MAX_POLICY = 64 * 1024


class Missing(LookupError):
    pass


def _private(path: Path, text: str) -> None:
    """Written whole, readable only by its owner."""
    part = path.with_name(path.name + ".part")
    part.write_text(text)
    part.chmod(0o600)
    part.replace(path)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Caller:
    """Who a call is from: the admin, or a set's token (its id, shown in the config's history)."""

    admin: bool
    set: str = ""
    id: str = ""

    def may(self, set_name: str) -> bool:
        return self.admin or self.set == set_name

    @property
    def name(self) -> str:
        # (The panel acts as the admin, named in the config's history as itself.)
        return (self.id or "admin") if self.admin else f"token {self.id}"


# How long a set's token lasts: chosen as it's made, up to a year, as GitLab's access tokens (the
# user's choice, 2026-12-27); 30 days unless said. A token kept from before tokens expired lasts a year
# from when it was made.
DAY = 86400
TOKEN_DAYS = 30
MAX_TOKEN_SECONDS = 365 * DAY
# An expired token is listed for a week after, so it's seen to have gone, then forgotten.
EXPIRED_SHOWN = 7 * DAY


def expires(kept: dict[str, Any]) -> int:
    return int(kept.get("expires") or kept["made"] + MAX_TOKEN_SECONDS)


class Tokens:
    """The admin token (`admin-token`, in the clear, as the manager's own is) and sets' tokens'
    hashes (`tokens.json`), in a folder only the harness's user can read. A set's token expires."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.lock = threading.Lock()

    def ensure_admin(self) -> None:
        path = self.folder / "admin-token"
        if not path.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            _private(path, f"hsa_{random.token_urlsafe(32)}\n")
            log.info("Made the config API's admin token.")

    def _admin(self) -> str:
        path = self.folder / "admin-token"
        return path.read_text().strip() if path.exists() else ""

    def _sets(self) -> dict[str, dict[str, Any]]:
        path = self.folder / "tokens.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def who(self, given: str) -> Caller | None:
        admin = self._admin()
        if admin and hmac.compare_digest(given.encode(), admin.encode()):
            return Caller(admin=True)
        match = SET_TOKEN.match(given)
        if not match:
            return None
        kept = self._sets().get(match.group(1))
        if kept and hmac.compare_digest(_hash(given), kept["hash"]):
            if time.time() >= expires(kept):
                return None  # (refused as a wrong one is, slowed down the same)
            return Caller(admin=False, set=kept["set"], id=match.group(1))
        return None

    def _forget_expired(self, kept: dict[str, dict[str, Any]]) -> None:
        now = time.time()
        for token_id in [i for i, t in kept.items() if now >= expires(t) + EXPIRED_SHOWN]:
            del kept[token_id]

    def issue(self, set_name: str, label: str = "", seconds: int = TOKEN_DAYS * DAY) -> tuple[str, str, int]:
        """A new token for the set, lasting `seconds` (a minute to a year). Says its id, the token
        (shown once: only its hash is kept) and when it expires."""
        if not 60 <= seconds <= MAX_TOKEN_SECONDS:
            raise ValueError("A token lasts from a minute to a year.")
        with self.lock:
            kept = self._sets()
            self._forget_expired(kept)
            token_id = random.token_hex(4)
            while token_id in kept:
                token_id = random.token_hex(4)
            token = f"hst_{token_id}_{random.token_urlsafe(32)}"
            made = int(time.time())
            kept[token_id] = {"set": set_name, "hash": _hash(token), "made": made, "expires": made + seconds}
            if label:
                kept[token_id]["label"] = label
            _private(self.folder / "tokens.json", json.dumps(kept, indent=1))
        return token_id, token, made + seconds

    def list(self, set_name: str) -> list[dict[str, Any]]:
        now = time.time()
        return [{"id": i, "made": t["made"], "expires": expires(t), "expired": now >= expires(t), "label": t.get("label", "")}
                for i, t in sorted(self._sets().items()) if t["set"] == set_name and now < expires(t) + EXPIRED_SHOWN]

    def revoke(self, set_name: str, token_id: str | None = None) -> int:
        """Revokes one of the set's tokens, or all of them. Says how many."""
        with self.lock:
            kept = self._sets()
            gone = [i for i, t in kept.items() if t["set"] == set_name and token_id in (None, i)]
            for i in gone:
                del kept[i]
            if gone:
                _private(self.folder / "tokens.json", json.dumps(kept, indent=1))
        return len(gone)


class Secrets:
    """Sets' credentials, `<folder>/<set>/<name>`, mounted read-only into that set's tool servers
    only (harness/launcher.py). Each set's folder is the harness's user's alone; the file itself is
    readable by the tool server's user inside its container, which a bind mount of it allows."""

    def __init__(self, folder: Path):
        self.folder = folder

    def put(self, set_name: str, name: str, data: bytes) -> None:
        where = self.folder / set_name
        where.mkdir(parents=True, exist_ok=True)
        where.chmod(0o700)
        part = where / f".{name}.part"
        part.write_bytes(data)
        part.chmod(0o444)
        part.replace(where / name)

    def read(self, set_name: str, name: str) -> bytes | None:
        path = self.folder / set_name / name
        return path.read_bytes() if path.is_file() else None

    def delete(self, set_name: str, name: str) -> bool:
        path = self.folder / set_name / name
        if not path.is_file():
            return False
        path.unlink()
        return True

    def list(self, set_name: str, declared: tuple[str, ...]) -> list[dict[str, Any]]:
        where = self.folder / set_name
        present = {p.name: int(p.stat().st_mtime) for p in where.iterdir() if p.is_file() and not p.name.startswith(".")} if where.is_dir() else {}
        return [{"name": n, "set": n in present, "at": present.get(n), "declared": n in declared} for n in sorted(set(declared) | set(present))]

    def remove_set(self, set_name: str) -> None:
        shutil.rmtree(self.folder / set_name, ignore_errors=True)


@dataclass
class Changes:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.added or self.changed or self.removed)

    def as_dict(self) -> dict[str, list[str]]:
        return {"added": self.added, "changed": self.changed, "removed": self.removed}


def _named(path: str) -> str:
    """A file of a set as what it is: Set, Policy <name>, ToolServer <name> or Agent <name>."""
    if path == "set.yaml":
        return "Set"
    folder, _, file = path.partition("/")
    kind = {"policies": "Policy", "tools": "ToolServer", "agents": "Agent"}.get(folder, folder)
    return f"{kind} {file.removesuffix('.yaml')}"


# Pulls an image by digest with a registry login ({"username", "password"}), or None for none.
Pull = Callable[[str, dict[str, str] | None], None]


class Configs:
    """Sets applied whole, after the checks the manager reads the config with, all or nothing."""

    def __init__(self, config_dir: Path, policies_dir: Path, secrets: Secrets, pull: Pull | None = None):
        self.config_dir = config_dir
        self.policies_dir = policies_dir
        self.secrets = secrets
        self.pull = pull
        self.lock = threading.Lock()

    def folder(self, set_name: str) -> Path:
        return self.config_dir / "sets" / set_name

    def names(self) -> list[str]:
        sets = self.config_dir / "sets"
        return sorted(p.name for p in sets.iterdir() if p.is_dir()) if sets.is_dir() else []

    def files(self, set_name: str) -> dict[str, bytes]:
        folder = self.folder(set_name)
        if not folder.is_dir():
            raise Missing(f"There's no set {set_name!r}.")
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}

    def manifests(self, set_name: str) -> str:
        return manifests.dump(manifests.from_files(set_name, self.files(set_name)))

    def declared(self, set_name: str) -> tuple[str, ...]:
        try:
            return configuration.load(self.config_dir, self.policies_dir).sets[set_name].credentials
        except (ConfigError, KeyError):
            return ()

    def create(self, set_name: str, by: Caller) -> None:
        with self.lock:
            if self.folder(set_name).exists():
                raise FileExistsError(f"There's a set {set_name!r} already.")
            # A set's name is its policies' namespace (the user's choice, 2026-12-27), so it can't be
            # the harness's own, nor one the harness's policies already use.
            if set_name == configuration.HARNESS_NAMESPACE or (self.policies_dir / set_name).is_dir():
                raise FileExistsError(f"{set_name} is a namespace of the harness's policies, so no set can be named it.")
            self.folder(set_name).mkdir(parents=True)
            (self.folder(set_name) / "set.yaml").write_text("{}\n")
            commit(self.config_dir, f"Made set {set_name} ({by.name})")

    def remove(self, set_name: str, by: Caller) -> None:
        with self.lock:
            if not self.folder(set_name).is_dir():
                raise Missing(f"There's no set {set_name!r}.")
            shutil.rmtree(self.folder(set_name))
            commit(self.config_dir, f"Removed set {set_name} ({by.name})")

    def _check(self, set_name: str, files: dict[str, bytes]) -> configuration.CredentialSet:
        """The config as it would be, read exactly as the manager reads it."""
        everything = {path: data for path, data in current_files(self.config_dir).items() if not path.startswith(f"sets/{set_name}/")}
        everything.update({f"sets/{set_name}/{path}": data for path, data in files.items()})
        with tempfile.TemporaryDirectory() as folder:
            for path, data in everything.items():
                if path.startswith("sets/"):
                    (Path(folder) / path).parent.mkdir(parents=True, exist_ok=True)
                    (Path(folder) / path).write_bytes(data)
            return configuration.load(Path(folder), self.policies_dir).sets[set_name]

    def _logins(self, checked: configuration.CredentialSet) -> list[tuple[str, dict[str, str] | None]]:
        """Each image to pull (each named by its digest), with the registry login its pull secret
        holds, or none for a public one (such as the demo's, demo/)."""
        pulls: list[tuple[str, dict[str, str] | None]] = []
        for server in checked.tool_servers.values():
            if not server.pull_secret:
                if configuration.DIGEST.match(server.image):
                    pulls.append((server.image, None))
                continue
            data = self.secrets.read(checked.name, server.pull_secret)
            if data is None:
                raise ConfigError(f"ToolServer {server.name}: send its pull secret {server.pull_secret} first (PUT .../secrets/{server.pull_secret}).")
            try:
                login = json.loads(data)
                assert isinstance(login, dict) and isinstance(login.get("username"), str) and isinstance(login.get("password"), str)
            except (ValueError, AssertionError):
                raise ConfigError(f"ToolServer {server.name}: its pull secret {server.pull_secret} must be JSON, {{\"username\": ..., \"password\": ...}}.") from None
            pulls.append((server.image, {"username": login["username"], "password": login["password"]}))
        return pulls

    def apply(self, set_name: str, text: str | bytes, by: Caller, dry_run: bool = False, prune: bool = False) -> tuple[int, dict[str, Any]]:
        """200 applied (or nothing to change, or a dry run), 409 it would remove something unasked."""
        files = manifests.to_files(manifests.parse(text, set_name))
        with self.lock:
            current = self.files(set_name)
            changes = Changes(
                added=[_named(p) for p in sorted(files) if p not in current],
                changed=[_named(p) for p in sorted(files) if p in current and current[p] != files[p]],
                removed=[_named(p) for p in sorted(current) if p not in files],
            )
            checked = self._check(set_name, files)
            logins = self._logins(checked)
            said = {"set": set_name, "changes": changes.as_dict(), "dry_run": dry_run, "applied": False}
            if changes.removed and not prune:
                return 409, said | {"detail": "This would remove what's listed as removed. Apply again with ?prune=true if that's meant."}
            if dry_run or changes.empty():
                return 200, said
            # An image that can't be pulled fails the apply, and nothing changes.
            for image, login in logins:
                if self.pull is None:
                    raise ConfigError("This harness can't pull images.")
                try:
                    self.pull(image, login)
                except Exception as error:
                    raise ConfigError(f"{image} couldn't be pulled: {error.__class__.__name__}: {error}") from None
            incoming = self.config_dir / ".apply"
            shutil.rmtree(incoming, ignore_errors=True)
            for path, data in files.items():
                (incoming / path).parent.mkdir(parents=True, exist_ok=True)
                (incoming / path).write_bytes(data)
            old = self.config_dir / ".applied"
            shutil.rmtree(old, ignore_errors=True)
            self.folder(set_name).rename(old)
            incoming.rename(self.folder(set_name))
            shutil.rmtree(old)
            counts = f"{len(changes.added)} added, {len(changes.changed)} changed, {len(changes.removed)} removed"
            commit(self.config_dir, f"Applied set {set_name} ({by.name}): {counts}")
            log.info("Applied set %s (%s): %s.", set_name, by.name, counts)
            return 200, said | {"applied": True}


class Policies:
    """The policies the reviewer checks agents' actions against: the harness's config, kept at
    <namespace>/<name>.md in its policies folder, and changed only with the admin token, so no set
    can weaken the rules it's held to. A harness starts with none: setup applies them, the harness's
    own (openp41ge/...) or a deployment's (the user's choice, 2026-12-26)."""

    def __init__(self, configs: Configs):
        self.configs = configs

    @property
    def folder(self) -> Path:
        return self.configs.policies_dir

    def path(self, policy_id: str) -> Path:
        return self.folder / f"{configuration.check_policy_id(policy_id, 'A policy id')}.md"

    def list(self) -> list[dict[str, Any]]:
        return [{"id": p.id, "version": p.version, "severity": p.severity, "base": p.base, "applies_to": list(p.applies_to)}
                for p in configuration.load_policies(self.folder).values()]

    def text(self, policy_id: str) -> str:
        path = self.path(policy_id)
        if not path.is_file():
            raise Missing(f"There's no policy {policy_id}.")
        return path.read_text()

    def _sets_with(self, policies: dict[str, configuration.Policy]) -> None:
        """Every set as it'd read with these policies: an agent naming one that's gone fails."""
        sets = self.configs.config_dir / "sets"
        for folder in sorted(sets.iterdir()) if sets.is_dir() else []:
            if folder.is_dir():
                configuration.load_set(folder, policies)

    def put(self, policy_id: str, text: str, by: Caller, dry_run: bool = False) -> dict[str, Any]:
        path = self.path(policy_id)
        policy = configuration.parse_policy(text)
        if policy.id != policy_id:
            raise ConfigError(f"It holds policy {policy.id}, not {policy_id}.")
        namespace = policy_id.partition("/")[0]
        if namespace in self.configs.names():
            raise ConfigError(f"The namespace {namespace} is set {namespace}'s: apply its policies with the set, as Policy manifests.")
        with self.configs.lock:
            before = path.read_text() if path.is_file() else None
            change = "added" if before is None else "unchanged" if before == text else "changed"
            if change != "unchanged" and not dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                commit(self.configs.config_dir, f"{change.capitalize()} policy {policy_id} ({by.name})")
        return {"policy": policy_id, "change": change, "dry_run": dry_run}

    def remove(self, policy_id: str, by: Caller) -> None:
        path = self.path(policy_id)
        with self.configs.lock:
            if not path.is_file():
                raise Missing(f"There's no policy {policy_id}.")
            left = {k: v for k, v in configuration.load_policies(self.folder).items() if k != policy_id}
            self._sets_with(left)
            path.unlink()
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
            commit(self.configs.config_dir, f"Removed policy {policy_id} ({by.name})")


class NewSet(BaseModel):
    name: str = Field(pattern=NAME.pattern)


class NewToken(BaseModel):
    # Where it's kept or what uses it, so it can be told apart when revoking.
    label: str = Field(default="", max_length=60)
    # How long it lasts: days, up to a year (30 unless said), or hours instead, for a token made for
    # one push (deploy/grant.sh).
    days: int | None = Field(default=None, ge=1, le=365)
    hours: int | None = Field(default=None, ge=1, le=24)

    def seconds(self) -> int:
        if self.days is not None and self.hours is not None:
            raise HTTPException(422, "Say days or hours, not both.")
        return self.hours * 3600 if self.hours is not None else (self.days or TOKEN_DAYS) * DAY


# The panel acts as the admin for sets and their tokens (the user's choice, 2026-12-27).
PANEL = Caller(admin=True, id="panel")


def panel_router(tokens: Tokens, configs: Configs, authorised: Callable[..., None]) -> APIRouter:
    """Sets and their tokens for the panel, through the manager's own API (its token): list the
    sets, make one, and issue or revoke a set's tokens. A token is shown once, as it's made; only
    its hash is kept. (POST to revoke, as the panel passes on only GET and POST.)"""
    panel = APIRouter(prefix="/api", dependencies=[Depends(authorised)])

    def known(set_name: str) -> None:
        if set_name not in configs.names():
            raise HTTPException(404, f"There's no set {set_name!r}.")

    @panel.get("/sets")
    def sets() -> dict[str, Any]:
        return {"sets": [{"name": name, "tokens": tokens.list(name)} for name in configs.names()]}

    @panel.post("/sets", status_code=201)
    def create(body: NewSet) -> dict[str, Any]:
        try:
            configs.create(body.name, PANEL)
        except FileExistsError as error:
            raise HTTPException(409, str(error)) from None
        log.info("Made set %s (panel).", body.name)
        return {"set": body.name}

    @panel.post("/sets/{set_name}/tokens", status_code=201)
    def issue(set_name: str, body: NewToken) -> dict[str, Any]:
        known(set_name)
        token_id, token, until = tokens.issue(set_name, body.label.strip(), body.seconds())
        log.info("Issued token %s for set %s (panel), until %s.", token_id, set_name, until)
        return {"id": token_id, "token": token, "label": body.label.strip(), "expires": until}

    @panel.post("/sets/{set_name}/tokens/{token_id}/revoke")
    def revoke(set_name: str, token_id: str) -> dict[str, Any]:
        known(set_name)
        if not tokens.revoke(set_name, token_id):
            raise HTTPException(404, "There's no such token for this set.")
        log.info("Revoked token %s of set %s (panel).", token_id, set_name)
        return {"revoked": token_id}

    return panel


def router(tokens: Tokens, secrets: Secrets, configs: Configs, removing: Callable[[str], None] = lambda _: None,
           applied: Callable[[str], None] = lambda _: None) -> APIRouter:
    policies = Policies(configs)
    """The API. `removing` is told of a set about to go (it refuses if the set's busy, and stops its
    tool servers), `applied` of a set just applied (to stop tool servers no longer in it)."""
    api = APIRouter(prefix=PREFIX)

    def caller(request: Request) -> Caller:
        given = request.headers.get("authorization", "")
        who = tokens.who(given.removeprefix("Bearer ").strip()) if given.startswith("Bearer ") else None
        if who is None:
            raise HTTPException(401, "That token isn't one of this harness's.")
        return who

    def admin(who: Caller = Depends(caller)) -> Caller:
        if not who.admin:
            raise HTTPException(403, "Only the admin token can do that.")
        return who

    def of(set_name: str, who: Caller) -> None:
        if not NAME.match(set_name):
            raise HTTPException(404, "There's no such set.")
        if not who.may(set_name):
            raise HTTPException(403, "This token is for another set.")
        if not configs.folder(set_name).is_dir():
            raise HTTPException(404, f"There's no set {set_name!r}.")

    @api.get("/sets")
    def list_sets(who: Caller = Depends(caller)) -> dict[str, Any]:
        return {"sets": [n for n in configs.names() if who.may(n)]}

    @api.post("/sets", status_code=201)
    def create_set(body: NewSet, who: Caller = Depends(admin)) -> dict[str, Any]:
        try:
            configs.create(body.name, who)
        except FileExistsError as error:
            raise HTTPException(409, str(error)) from None
        log.info("Made set %s (%s).", body.name, who.name)
        return {"set": body.name}

    @api.delete("/sets/{set_name}")
    def remove_set(set_name: str, who: Caller = Depends(admin)) -> dict[str, Any]:
        of(set_name, who)
        try:
            removing(set_name)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        configs.remove(set_name, who)
        secrets.remove_set(set_name)
        tokens.revoke(set_name)
        log.info("Removed set %s, its secrets and its tokens (%s).", set_name, who.name)
        return {"removed": set_name}

    @api.put("/sets/{set_name}")
    async def apply(set_name: str, request: Request, dryRun: bool = False, prune: bool = False, who: Caller = Depends(caller)) -> Response:  # noqa: N803
        of(set_name, who)
        body = await request.body()
        if len(body) > MAX_MANIFESTS:
            raise HTTPException(413, f"The manifests are over {MAX_MANIFESTS // 1024} KiB.")
        try:
            status, said = configs.apply(set_name, body, who, dry_run=dryRun, prune=prune)
        except (ConfigError, UnicodeDecodeError) as error:
            raise HTTPException(400, f"Nothing changed: {error}") from None
        if said["applied"]:
            applied(set_name)
        return JSONResponse(said, status_code=status)

    @api.get("/sets/{set_name}")
    def get_set(set_name: str, who: Caller = Depends(caller)) -> Response:
        of(set_name, who)
        return Response(configs.manifests(set_name), media_type="application/yaml")

    @api.get("/sets/{set_name}/secrets")
    def list_secrets(set_name: str, who: Caller = Depends(caller)) -> dict[str, Any]:
        of(set_name, who)
        return {"secrets": secrets.list(set_name, configs.declared(set_name))}

    @api.put("/sets/{set_name}/secrets/{name}")
    async def put_secret(set_name: str, name: str, request: Request, who: Caller = Depends(caller)) -> dict[str, Any]:
        of(set_name, who)
        if not NAME.match(name):
            raise HTTPException(400, "A secret's name is lower case letters, digits and dashes, starting with a letter.")
        data = await request.body()
        if not data or len(data) > MAX_SECRET:
            raise HTTPException(400, f"A secret is 1 byte to {MAX_SECRET // 1024} KiB.")
        secrets.put(set_name, name, data)
        log.info("Set secret %s of set %s (%s).", name, set_name, who.name)
        return {"set": True}

    @api.delete("/sets/{set_name}/secrets/{name}")
    def delete_secret(set_name: str, name: str, who: Caller = Depends(caller)) -> dict[str, Any]:
        of(set_name, who)
        if not NAME.match(name) or not secrets.delete(set_name, name):
            raise HTTPException(404, "There's no such secret.")
        log.info("Removed secret %s of set %s (%s).", name, set_name, who.name)
        return {"removed": True}

    @api.get("/sets/{set_name}/tokens")
    def list_tokens(set_name: str, who: Caller = Depends(admin)) -> dict[str, Any]:
        of(set_name, who)
        return {"tokens": tokens.list(set_name)}

    @api.post("/sets/{set_name}/tokens", status_code=201)
    def issue_token(set_name: str, body: NewToken | None = None, who: Caller = Depends(admin)) -> dict[str, Any]:
        of(set_name, who)
        body = body or NewToken()
        token_id, token, until = tokens.issue(set_name, body.label.strip(), body.seconds())
        log.info("Issued token %s for set %s, until %s.", token_id, set_name, until)
        return {"id": token_id, "token": token, "expires": until, "note": "Shown once: only its hash is kept."}

    @api.delete("/sets/{set_name}/tokens/{token_id}")
    def revoke_token(set_name: str, token_id: str, who: Caller = Depends(admin)) -> dict[str, Any]:
        of(set_name, who)
        if not tokens.revoke(set_name, token_id):
            raise HTTPException(404, "There's no such token for this set.")
        log.info("Revoked token %s of set %s.", token_id, set_name)
        return {"revoked": token_id}

    # MARK: Policies (any token may read them, as a set's agents are checked against them; only the
    # admin token changes them)

    @api.get("/policies")
    def list_policies(who: Caller = Depends(caller)) -> dict[str, Any]:
        return {"policies": policies.list()}

    @api.get("/policies/{namespace}/{name}")
    def get_policy(namespace: str, name: str, who: Caller = Depends(caller)) -> Response:
        try:
            return Response(policies.text(f"{namespace}/{name}"), media_type="text/markdown")
        except (Missing, ConfigError) as error:
            raise HTTPException(404, str(error)) from None

    @api.put("/policies/{namespace}/{name}")
    async def put_policy(namespace: str, name: str, request: Request, dryRun: bool = False, who: Caller = Depends(admin)) -> dict[str, Any]:  # noqa: N803
        body = await request.body()
        if len(body) > MAX_POLICY:
            raise HTTPException(413, f"A policy is at most {MAX_POLICY // 1024} KiB.")
        try:
            said = policies.put(f"{namespace}/{name}", body.decode(), who, dry_run=dryRun)
        except (ConfigError, UnicodeDecodeError) as error:
            raise HTTPException(400, f"Nothing changed: {error}") from None
        if said["change"] != "unchanged" and not dryRun:
            log.info("%s policy %s/%s (%s).", said["change"].capitalize(), namespace, name, who.name)
        return said

    @api.delete("/policies/{namespace}/{name}")
    def remove_policy(namespace: str, name: str, who: Caller = Depends(admin)) -> dict[str, Any]:
        if not configuration.POLICY_ID.match(f"{namespace}/{name}"):
            raise HTTPException(404, "There's no such policy.")
        try:
            policies.remove(f"{namespace}/{name}", who)
        except Missing as error:
            raise HTTPException(404, str(error)) from None
        except ConfigError as error:
            raise HTTPException(409, f"Not removed, as an agent still names it: {error}") from None
        log.info("Removed policy %s/%s (%s).", namespace, name, who.name)
        return {"removed": f"{namespace}/{name}"}

    return api
