"""The manager: plain code that reads configs, starts agents' and tool servers' containers,
reviews everything into and out of each agent, stops a run at any finding, and hands every event to the record tool each
agent names. It holds no model, never runs anything a model wrote, and keeps nothing of
businesses' runs: its only state is its config (the user's rule, 2026-12-24).

Its API is for the admin panel only, on an internal network, with a token the panel holds.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from . import api as config_api
from . import config as configuration
from .config import ConfigError
from .egress import Link
from .images import Pulled
from .provider import OpenAICompatible, Provider
from .memory import ID as ID_PATTERN
from .memory import Memory
from .reviewer import Reviewer
from .runlog import RunLog
from .runs import RunEngine, RunError
from .state import State

log = logging.getLogger("harness.manager")


class Settings:
    def __init__(self, env: dict[str, str] = os.environ):  # type: ignore[assignment]
        self.config_dir = Path(env.get("HARNESS_CONFIG", "/config"))
        # The reviewer's policies are the harness's config too, applied through its API (harness/api.py,
        # Policies): none until setup applies them (the user's choice, 2026-12-26).
        self.policies_dir = Path(env["HARNESS_POLICIES"]) if env.get("HARNESS_POLICIES") else self.config_dir / "policies"
        self.run_dir = Path(env.get("HARNESS_RUN", "/run/harness"))
        self.host_run_dir = env.get("HARNESS_HOST_RUN", "")
        self.host_secrets_dir = env.get("HARNESS_HOST_SECRETS", "")
        # The config API's tokens, and the secrets it writes (harness/api.py): the host's folders,
        # as the manager's container sees them.
        self.api_dir = Path(env.get("HARNESS_API", "/api"))
        self.secrets_dir = Path(env.get("HARNESS_SECRETS", "/secrets"))
        # The manager's own running state (harness/state.py): what's live, schedules, what's held.
        self.state_dir = Path(env.get("HARNESS_STATE", "/state"))
        # The egress relay's control socket (harness/egress.py), in the run folder it shares with it.
        self.egress_control = env.get("HARNESS_EGRESS_CONTROL", str(self.run_dir / "egress" / "socket"))
        self.image = env.get("HARNESS_IMAGE", "harness:dev")
        # The harness assumes no model (the user's rule, 2026-12-24): the deployment names the one
        # model every agent runs on and its reviewer, and the manager won't start without them.
        self.model_url = env.get("HARNESS_MODEL_URL", "")
        # The manager has no way out of its own: it reaches the agents' model server through a relay
        # to that one address (harness/relay.py; deploy/compose.yaml), so the URL keeps its path and
        # scheme and only its host and port become the relay's.
        relay = env.get("HARNESS_MODEL_RELAY", "")
        if relay and self.model_url:
            from urllib.parse import urlsplit, urlunsplit

            url = urlsplit(self.model_url)
            self.model_url = urlunsplit((url.scheme, relay, url.path, url.query, url.fragment))
        self.model = env.get("HARNESS_MODEL", "")
        self.reviewer_url = env.get("HARNESS_REVIEWER_URL", "")
        self.reviewer_model = env.get("HARNESS_REVIEWER_MODEL", "")
        names = ("HARNESS_MODEL_URL", "HARNESS_MODEL", "HARNESS_REVIEWER_URL", "HARNESS_REVIEWER_MODEL")
        missing = [name for name in names if not env.get(name)]
        if missing:
            raise SystemExit(f"Set {' and '.join(missing)}: the agents' model and the reviewer's, and their servers, which the deployment chooses.")
        self.token = env.get("HARNESS_MANAGER_TOKEN", "")
        self.max_concurrent = int(env.get("HARNESS_MAX_CONCURRENT", "4"))
        # How long an ended run stays in memory for the panel to show how it ended.
        self.linger_seconds = int(env.get("HARNESS_LINGER_SECONDS", "600"))
        # How many days the run log keeps each run's who, what and when (harness/runlog.py), 0 for
        # none: 30 by default (the user's choice, 2026-12-26).
        try:
            self.run_log_days = int(env.get("HARNESS_RUN_LOG_DAYS", "30"))
        except ValueError:
            self.run_log_days = -1
        if self.run_log_days < 0:
            raise SystemExit("HARNESS_RUN_LOG_DAYS must be a whole number of days, 0 or more.")
        # The panel's address as people reach it, for the link in a stopped or failed run's report
        # (report_to); optional.
        self.panel_url = env.get("HARNESS_PANEL_URL", "")
        if self.panel_url and not self.panel_url.startswith("https://"):
            raise SystemExit("HARNESS_PANEL_URL must be the panel's https:// address.")


class DrainBody(BaseModel):
    on: bool


def unfolded(text: str) -> str:
    if any(line.lstrip().startswith("#") for line in text.splitlines()):
        return text
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return text
    if not isinstance(data, dict):
        return text
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=float("inf"))


def create_app(settings: Settings, engine: RunEngine | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    load = lambda: configuration.load(settings.config_dir, settings.policies_dir)  # noqa: E731
    state: dict[str, Any] = {"engine": engine, "client": client}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = None
        if state["engine"] is None:
            from .launcher import Launcher
            from .tools import MCPTools

            http = httpx.AsyncClient()
            state["client"] = http
            model = OpenAICompatible(Provider("model", settings.model_url.rstrip("/")), http)
            reviewer_adapter = OpenAICompatible(Provider("reviewer", settings.reviewer_url.rstrip("/")), http)
            state["engine"] = RunEngine(
                load, Memory(settings.linger_seconds), model, settings.model, Reviewer(reviewer_adapter, settings.reviewer_model),
                Launcher(settings.image, settings.host_run_dir, settings.host_secrets_dir, settings.model), MCPTools(), settings.run_dir,
                max_concurrent=settings.max_concurrent,
                state=State(settings.state_dir), egress=Link(settings.egress_control),
                runlog=RunLog(settings.state_dir, settings.run_log_days), panel_url=settings.panel_url,
                released=tidy_images,
            )
            await asyncio.to_thread(state["engine"].clear_leftovers)
            await asyncio.to_thread(tidy_images)
            # First, anything to catch up on: runs a restart cut off, runs held while it drained,
            # schedules missed while it was down (the user's choice, 2026-12-26).
            await state["engine"].recover()
            scheduler = asyncio.create_task(state["engine"].scheduler())
        yield
        if scheduler:
            scheduler.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    # The config API (harness/api.py), with tokens of its own, not the panel's.
    tokens = config_api.Tokens(settings.api_dir)
    tokens.ensure_admin()
    secrets_store = config_api.Secrets(settings.secrets_dir)

    # The tool server images the harness pulled, each removed once no set names it and no container
    # is made from it (harness/images.py; the user's choice, 2026-12-27).
    pulled = Pulled(settings.state_dir)

    def pull(image: str, login: dict[str, str] | None) -> None:
        if state["engine"].launcher.pull(image, login):
            pulled.add(image)

    def tidy_images() -> None:
        launcher = run_engine().launcher
        if not hasattr(launcher, "remove_image"):
            return
        # Under the config's lock, so an image an apply has just pulled, before its files are
        # written, is never taken for one no set names.
        with configs.lock:
            try:
                named = {server.image for set_ in load().sets.values() for server in set_.tool_servers.values()}
            except ConfigError:
                return
            gone = pulled.tidy(named, launcher.remove_image)
        if gone:
            log.info("Removed images no tool server uses now: %s.", ", ".join(gone))

    def tidy_soon() -> None:
        asyncio.get_running_loop().run_in_executor(None, tidy_images)

    def removing(set_name: str) -> None:
        if any(live.set.name == set_name for live in run_engine().live.values()):
            raise ValueError(f"Set {set_name} has runs going on: remove it once they've ended.")
        if hasattr(run_engine().launcher, "clear_tools"):
            run_engine().launcher.clear_tools(set_name)

    def applied(set_name: str) -> None:
        try:
            keep = frozenset(load().sets[set_name].tool_servers)
        except (ConfigError, KeyError):
            return
        if hasattr(run_engine().launcher, "clear_tools"):
            gone = run_engine().launcher.clear_tools(set_name, keep)
            if gone:
                log.info("Stopped set %s's tool servers no longer in it: %s.", set_name, ", ".join(gone))
        tidy_soon()

    configs = config_api.Configs(settings.config_dir, settings.policies_dir, secrets_store, pull)
    app.include_router(config_api.router(tokens, secrets_store, configs, removing, applied))

    def authorised(request: Request) -> None:
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not settings.token or not hmac.compare_digest(given, settings.token):
            raise HTTPException(401, "Not signed in.")

    # Sets and their tokens, from the panel (the user's choice, 2026-12-27).
    app.include_router(config_api.panel_router(tokens, configs, authorised))

    def run_engine() -> RunEngine:
        return state["engine"]

    def problem(error: Exception) -> HTTPException:
        return HTTPException(400, str(error))

    def text(*parts: str) -> str:
        """A config file as it was submitted, for the panel to show: with its long lines unfolded, as
        files applied before 27 December were written folded at 80 characters (one with comments is
        shown as it is, as writing it again would lose them)."""
        path = settings.config_dir.joinpath(*parts)
        return unfolded(path.read_text()) if path.is_file() else ""

    # The config is shown, never changed, here: it comes only from a submission (harness/submit.py).
    @app.get("/api/overview", dependencies=[Depends(authorised)])
    def overview() -> dict[str, Any]:
        config = load()
        return {
            "model": settings.model,
            "reviewer_model": settings.reviewer_model,
            "policies": [
                {"id": p.id, "version": p.version, "severity": p.severity, "applies_to": p.applies_to, "base": p.base, "text": p.text}
                for p in config.policies.values()
            ],
            "sets": [
                {
                    "name": s.name, "description": s.description, "timezone": s.timezone, "yaml": text("sets", s.name, "set.yaml"),
                    # The set's own policies (<set>/<name>), for its agents that name them.
                    "policies": [
                        {"id": p.id, "version": p.version, "severity": p.severity, "applies_to": p.applies_to, "base": False, "text": p.text, "set": s.name}
                        for p in s.policies.values()
                    ],
                    "tool_servers": [
                        {"name": t.name, "image": t.image, "tools": t.tools, "egress": t.egress, "credentials": t.credentials,
                         "healthcheck": {"path": t.healthcheck.path, "timeout_seconds": t.healthcheck.timeout_seconds} if t.healthcheck else None,
                         "yaml": text("sets", s.name, "tools", f"{t.name}.yaml")}
                        for t in s.tool_servers.values()
                    ],
                    "agents": [
                        {
                            "id": a.id, "name": a.name, "instructions": a.instructions, "tools": a.tools,
                            "policies": a.policies, "max_steps": a.max_steps,
                            "keep": a.keep.as_dict(), "latest_only": a.latest_only, "record_to": a.record_to, "report_to": a.report_to, "one_at_a_time": a.one_at_a_time,
                            "schedule": {"cron": a.schedule.cron, "catch_up_window": a.schedule.catch_up_window} if a.schedule else None,
                            "yaml": text("sets", s.name, "agents", f"{a.id}.yaml"),
                        }
                        for a in s.agents.values()
                    ],
                }
                for s in config.sets.values()
            ],
        }

    # Nothing here sends a run a message: runs come from triggers (the user's choice, 2026-12-25:
    # automation, never prompts). A person may start an agent by hand, as its schedule would, for
    # testing or when a catch-up window has passed (the user's choice, 2026-12-26): its job is in its
    # instructions, so nothing is typed. One at a time and draining still hold.
    @app.post("/api/sets/{set_name}/agents/{agent_id}/run", dependencies=[Depends(authorised)])
    async def run_now(set_name: str, agent_id: str) -> dict[str, Any]:
        try:
            agent = load().agent(set_name, agent_id)
        except ConfigError as error:
            raise HTTPException(404, str(error)) from None
        try:
            meta = await run_engine().begin(set_name, agent.id, "by hand")
        except RunError as error:
            raise problem(error) from None
        log.info("Started %s/%s by hand.", set_name, agent_id)
        return {"run": {"id": meta["id"], "set": set_name, "agent": agent_id}}


    @app.get("/api/runs", dependencies=[Depends(authorised)])
    def runs() -> dict[str, Any]:
        """The runs held (going on, or just ended), and before them those in the run log: only
        their who, what and when."""
        held = run_engine().memory.runs()
        ids = {run["id"] for run in held}
        return {"runs": held, "past": [run for run in run_engine().runlog.runs() if run["id"] not in ids], "log_days": run_engine().runlog.days}

    @app.get("/api/sets/{set_name}/runs/{run_id}", dependencies=[Depends(authorised)])
    def run(set_name: str, run_id: str) -> dict[str, Any]:
        try:
            meta = run_engine().memory.run(set_name, run_id)
        except ValueError:
            meta = None
        if not meta:
            logged = run_engine().runlog.run(set_name, run_id) if ID_PATTERN.match(run_id) else None
            if logged:
                return {"run": logged, "events": [], "live": False, "past": True}
            raise HTTPException(404, "That run isn't held any more, nor in the run log. Its record is with its business.")
        return {"run": meta, "events": run_engine().memory.events(set_name, run_id), "live": run_id in run_engine().live}

    # Draining, before a deploy (harness/drain.py): live runs finish, nothing new starts, and
    # schedules that come due are held until the manager's back (the user's choice, 2026-12-26).
    @app.get("/api/drain", dependencies=[Depends(authorised)])
    def drain_state() -> dict[str, Any]:
        engine = run_engine()
        return {"draining": engine.draining, "held": len(engine.state.data["held"]),
                "live": [{"id": i, "set": l.set.name, "agent": l.agent.id, "status": l.meta.get("status")} for i, l in engine.live.items()]}

    @app.post("/api/drain", dependencies=[Depends(authorised)])
    def drain(body: DrainBody) -> dict[str, Any]:
        run_engine().draining = body.on
        log.info("Draining: %s.", "on, for a deploy" if body.on else "off")
        return drain_state()

    @app.get("/api/health", dependencies=[Depends(authorised)])
    async def health() -> dict[str, Any]:
        result: dict[str, Any] = {"live_runs": len(run_engine().live), "draining": run_engine().draining}
        try:
            result["model"] = await run_engine().model.models()
        except Exception as error:
            result["model"] = f"unreachable ({error.__class__.__name__})"
        try:
            result["reviewer"] = await run_engine().reviewer.adapter.models()
        except Exception as error:
            result["reviewer"] = f"unreachable ({error.__class__.__name__})"
        return result

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()
    if not settings.token:
        raise SystemExit("HARNESS_MANAGER_TOKEN isn't set.")
    # Only the panel's network: tool servers share the manager's other networks.
    host = os.environ.get("HARNESS_LISTEN", "127.0.0.1")
    uvicorn.run(create_app(settings), host=host, port=8100, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
