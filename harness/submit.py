"""A submission: the deployment's credential sets, their tool servers and their agents, sent from
the deployment's own repo, become the harness's config (the user's choice, 2026-12-24: the repo is
the only source, and the panel shows the config but never changes it). If the harness ever loses
its data, submitting again puts every set and agent back.

Run inside the manager's container, with the config as a tar on stdin (deploy/submit.sh does this):

    python -m harness.submit            check it, and say what would change
    python -m harness.submit --apply    and make the change, committed to the config's git history

Everything is checked first, as the manager reads it; if anything is wrong, nothing changes. A
submission that would take away a set, a tool server or an agent says which, and changes nothing
unless --remove is given too, so nothing is removed without being seen.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import config as configuration
from .config import ConfigError

NAME = r"[a-z][a-z0-9-]{0,39}"
# Every file a submission may hold. Anything else is refused, so nothing stray joins the config.
PATHS = re.compile(rf"^sets/{NAME}/(set\.yaml|tools/{NAME}\.yaml|agents/{NAME}\.yaml)$")
MAX_FILE = 256 * 1024


class SubmitError(ValueError):
    pass


def read_tar(data: bytes) -> dict[str, bytes]:
    """The submission's files, by path. Folders are fine; links, devices and stray files aren't."""
    files: dict[str, bytes] = {}
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
    except tarfile.TarError as error:
        raise SubmitError(f"The submission isn't a tar: {error}") from None
    with archive:
        for member in archive.getmembers():
            path = member.name.removeprefix("./").rstrip("/")
            if path.startswith("/") or ".." in path.split("/"):
                raise SubmitError(f"{member.name} points outside the submission.")
            if not path or any(part.startswith(".") for part in path.split("/")):
                continue  # the folder itself, and hidden files such as .DS_Store
            if member.isdir():
                continue
            if not member.isfile():
                raise SubmitError(f"{path} isn't a plain file.")
            if not PATHS.match(path):
                raise SubmitError(f"{path} isn't part of a submission: only sets/<set>/set.yaml, tools/<server>.yaml and agents/<agent>.yaml are.")
            if member.size > MAX_FILE:
                raise SubmitError(f"{path} is over {MAX_FILE // 1024} KiB.")
            files[path] = archive.extractfile(member).read()  # type: ignore[union-attr]
    if not files:
        raise SubmitError("The submission has no sets in it.")
    return files


def current_files(config_dir: Path) -> dict[str, bytes]:
    """What the config holds now, except its git history."""
    found: dict[str, bytes] = {}
    for path in sorted(config_dir.rglob("*")):
        relative = path.relative_to(config_dir).as_posix()
        if relative.split("/")[0] == ".git" or not path.is_file():
            continue
        found[relative] = path.read_bytes()
    return found


def write(folder: Path, files: dict[str, bytes]) -> None:
    for path, content in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def check(files: dict[str, bytes], policies_dir: Path) -> configuration.Config:
    """The submission read exactly as the manager will read it."""
    with tempfile.TemporaryDirectory() as folder:
        write(Path(folder), files)
        return configuration.load(Path(folder), policies_dir)


@dataclass
class Plan:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)  # sets, tool servers and agents
    stray: list[str] = field(default_factory=list)  # other files, such as an old providers.yaml

    def empty(self) -> bool:
        return not (self.added or self.changed or self.removed or self.stray)

    def lines(self) -> list[str]:
        return ([f"+ {p}" for p in self.added] + [f"~ {p}" for p in self.changed]
                + [f"- {p}" for p in self.removed] + [f"- {p} (not part of a submission)" for p in self.stray])


def plan(current: dict[str, bytes], files: dict[str, bytes]) -> Plan:
    result = Plan()
    for path in sorted(files):
        if path not in current:
            result.added.append(path)
        elif current[path] != files[path]:
            result.changed.append(path)
    for path in sorted(set(current) - set(files)):
        (result.removed if PATHS.match(path) else result.stray).append(path)
    return result


def apply(config_dir: Path, files: dict[str, bytes], summary: str) -> None:
    """Writes the submission beside the config, swaps it in, and commits it."""
    incoming = config_dir / ".incoming"
    shutil.rmtree(incoming, ignore_errors=True)
    write(incoming, files)
    for path in config_dir.iterdir():
        if path.name in (".git", ".incoming", "policies"):
            continue
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    for path in incoming.iterdir():
        path.rename(config_dir / path.name)
    incoming.rmdir()
    commit(config_dir, summary)


def commit(config_dir: Path, summary: str) -> None:
    """Commits the config as it is now to its git history (made if it has none)."""
    env = {**os.environ, "GIT_AUTHOR_NAME": "harness submit", "GIT_AUTHOR_EMAIL": "submit@harness.local",
           "GIT_COMMITTER_NAME": "harness submit", "GIT_COMMITTER_EMAIL": "submit@harness.local"}
    if not (config_dir / ".git").exists():
        subprocess.run(["git", "-C", str(config_dir), "init", "-q", "-b", "main"], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(config_dir), "add", "-A"], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(config_dir), "commit", "-q", "-m", summary], check=True, env=env, capture_output=True)


def submit(data: bytes, config_dir: Path, policies_dir: Path, do_apply: bool, remove: bool) -> tuple[int, list[str]]:
    """Returns an exit code and what to say: 0 done (or nothing to do), 1 refused, 2 needs --remove."""
    try:
        files = read_tar(data)
        submitted = check(files, policies_dir)
    except (SubmitError, ConfigError) as error:
        return 1, [f"Nothing changed: {error}"]
    # (The policies are applied through the API on their own, never by a submission.)
    result = plan({p: d for p, d in current_files(config_dir).items() if not p.startswith("policies/")}, files)
    agents = sum(len(s.agents) for s in submitted.sets.values())
    counts = f"{len(submitted.sets)} sets, {agents} agents"
    if result.empty():
        return 0, [f"The harness already has this config ({counts})."]
    said = result.lines()
    if result.removed and not remove:
        return 2, said + ["Nothing changed: this would remove what's marked -. Submit again with --remove if that's meant."]
    if not do_apply:
        return 0, said + [f"Checked ({counts}). Nothing changed yet: --apply makes the change."]
    apply(config_dir, files, f"Submitted: {len(result.added)} added, {len(result.changed)} changed, "
                             f"{len(result.removed) + len(result.stray)} removed ({counts})")
    return 0, said + [f"Done ({counts}), committed to the config's history."]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m harness.submit", description="Submit the deployment's config, as a tar on stdin.")
    parser.add_argument("--apply", action="store_true", help="make the change (otherwise only check it)")
    parser.add_argument("--remove", action="store_true", help="allow sets, tool servers and agents to be removed")
    args = parser.parse_args()
    config_dir = Path(os.environ.get("HARNESS_CONFIG", "/config"))
    policies_dir = Path(os.environ.get("HARNESS_POLICIES") or config_dir / "policies")
    code, lines = submit(sys.stdin.buffer.read(), config_dir, policies_dir, args.apply, args.remove)
    print("\n".join(lines))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
