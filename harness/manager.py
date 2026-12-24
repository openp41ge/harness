"""The manager: plain code that reads configs, starts agents' and tool servers' containers,
reviews every action, holds what needs approval, and records everything. It holds no model and
never runs anything a model wrote.

Its API is for the admin panel only, on an internal network, with a token the panel holds.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from . import config as configuration
from .config import ConfigError, Keep, agent_yaml, parse_agent
from .provider import OpenAICompatible, Providers
from .records import Records
from .reviewer import Reviewer
from .runs import RunEngine, RunError

log = logging.getLogger("harness.manager")


class Settings:
    def __init__(self, env: dict[str, str] = os.environ):  # type: ignore[assignment]
        self.config_dir = Path(env.get("HARNESS_CONFIG", "/config"))
        self.policies_dir = Path(env.get("HARNESS_POLICIES", "/app/policies"))
        self.data_dir = Path(env.get("HARNESS_DATA", "/data"))
        self.run_dir = Path(env.get("HARNESS_RUN", "/run/harness"))
        self.host_run_dir = env.get("HARNESS_HOST_RUN", "")
        self.host_secrets_dir = env.get("HARNESS_HOST_SECRETS", "")
        self.image = env.get("HARNESS_IMAGE", "harness:dev")
        # The harness assumes no model (the user's rule, 2026-12-24): the deployment names its
        # reviewer, and the manager won't start without one.
        self.reviewer_url = env.get("HARNESS_REVIEWER_URL", "")
        self.reviewer_model = env.get("HARNESS_REVIEWER_MODEL", "")
        missing = [name for name, value in (("HARNESS_REVIEWER_URL", self.reviewer_url), ("HARNESS_REVIEWER_MODEL", self.reviewer_model)) if not value]
        if missing:
            raise SystemExit(f"Set {' and '.join(missing)}: the reviewer's server and model, which the deployment chooses.")
        self.token = env.get("HARNESS_MANAGER_TOKEN", "")
        self.max_concurrent = int(env.get("HARNESS_MAX_CONCURRENT", "4"))
        self.hold_seconds = int(env.get("HARNESS_HOLD_SECONDS", "3600"))


class AgentBody(BaseModel):
    name: str = Field(max_length=80)
    model: str
    instructions: str = Field(max_length=20_000)
    tools: list[str] = []
    policies: list[str] = []
    schedule: dict[str, str] | None = None
    max_steps: int = 12
    idle_seconds: int = 300


class MessageBody(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)


class DecisionBody(BaseModel):
    approve: bool
    by: str = Field(default="panel", max_length=80)


def commit(config_dir: Path, path: Path, message: str) -> None:
    """Every change to an agent's powers is committed, so it has a history."""
    env = {**os.environ, "GIT_AUTHOR_NAME": "harness panel", "GIT_AUTHOR_EMAIL": "panel@harness.local",
           "GIT_COMMITTER_NAME": "harness panel", "GIT_COMMITTER_EMAIL": "panel@harness.local"}
    subprocess.run(["git", "-C", str(config_dir), "add", str(path.relative_to(config_dir))], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(config_dir), "commit", "-q", "-m", message], check=True, env=env, capture_output=True)


def create_app(settings: Settings, engine: RunEngine | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    records = Records(settings.data_dir)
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
            records.mark_interrupted()
            reviewer_adapter = OpenAICompatible(configuration.Provider("reviewer", "openai-completions", settings.reviewer_url.rstrip("/")), http)
            state["engine"] = RunEngine(
                load, records, lambda cfg: Providers(cfg.providers, http), Reviewer(reviewer_adapter, settings.reviewer_model),
                Launcher(settings.image, settings.host_run_dir, settings.host_secrets_dir), MCPTools(), settings.run_dir,
                max_concurrent=settings.max_concurrent, hold_seconds=settings.hold_seconds,
            )
            scheduler = asyncio.create_task(state["engine"].scheduler())
        yield
        if scheduler:
            scheduler.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def authorised(request: Request) -> None:
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not settings.token or not hmac.compare_digest(given, settings.token):
            raise HTTPException(401, "Not signed in.")

    def run_engine() -> RunEngine:
        return state["engine"]

    def problem(error: Exception) -> HTTPException:
        return HTTPException(400, str(error))

    @app.get("/api/overview", dependencies=[Depends(authorised)])
    def overview() -> dict[str, Any]:
        config = load()
        return {
            "models": [f"{name}/" for name in config.providers],
            "policies": [
                {"id": p.id, "version": p.version, "severity": p.severity, "applies_to": p.applies_to, "base": p.base, "text": p.text}
                for p in config.policies.values()
            ],
            "sets": [
                {
                    "name": s.name, "description": s.description, "timezone": s.timezone,
                    "tool_servers": [{"name": t.name, "image": t.image, "tools": t.tools} for t in s.tool_servers.values()],
                    "agents": [
                        {
                            "id": a.id, "name": a.name, "model": a.model, "instructions": a.instructions, "tools": a.tools,
                            "policies": a.policies, "max_steps": a.max_steps, "idle_seconds": a.idle_seconds,
                            "keep": a.keep.as_dict(), "latest_only": a.latest_only,
                            "schedule": {"cron": a.schedule.cron, "message": a.schedule.message} if a.schedule else None,
                        }
                        for a in s.agents.values()
                    ],
                }
                for s in config.sets.values()
            ],
        }

    @app.get("/api/models", dependencies=[Depends(authorised)])
    async def models() -> dict[str, Any]:
        config = load()
        providers = Providers(config.providers, state["client"])
        found: list[str] = []
        for name, adapter in providers.adapters.items():
            try:
                found += [f"{name}/{model}" for model in await adapter.models()]
            except Exception:
                continue
        return {"models": found}

    @app.put("/api/sets/{set_name}/agents/{agent_id}", dependencies=[Depends(authorised)])
    def save_agent(set_name: str, agent_id: str, body: AgentBody) -> dict[str, Any]:
        config = load()
        if set_name not in config.sets:
            raise HTTPException(404, "There's no such credential set.")
        try:
            data = body.model_dump()
            # The panel doesn't edit what an agent's record keeps, so a save carries it over.
            existing = config.sets[set_name].agents.get(agent_id)
            if existing:
                if existing.keep != Keep():
                    data["keep"] = existing.keep.as_dict()
                if existing.latest_only:
                    data["latest_only"] = list(existing.latest_only)
            agent = parse_agent(config.providers, config.policies, config.sets[set_name], agent_id, data)
        except ConfigError as error:
            raise problem(error) from None
        folder = settings.config_dir / "sets" / set_name / "agents"
        folder.mkdir(exist_ok=True)
        path = folder / f"{agent_id}.yaml"
        existed = path.exists()
        path.write_text(agent_yaml(agent))
        commit(settings.config_dir, path, f"{'Change' if existed else 'Create'} agent {agent_id} in {set_name}")
        return {"saved": agent_id}

    @app.post("/api/sets/{set_name}/agents/{agent_id}/runs", dependencies=[Depends(authorised)])
    async def start_run(set_name: str, agent_id: str, body: MessageBody) -> dict[str, Any]:
        try:
            return await run_engine().start(set_name, agent_id, body.message, "panel")
        except (ConfigError, RunError) as error:
            raise problem(error) from None

    @app.post("/api/sets/{set_name}/runs/{run_id}/messages", dependencies=[Depends(authorised)])
    def follow_up(set_name: str, run_id: str, body: MessageBody) -> dict[str, Any]:
        try:
            run_engine().follow_up(set_name, run_id, body.message)
        except RunError as error:
            raise problem(error) from None
        return {"sent": True}

    @app.get("/api/runs", dependencies=[Depends(authorised)])
    def runs() -> dict[str, Any]:
        return {"runs": records.runs()}

    @app.get("/api/sets/{set_name}/runs/{run_id}", dependencies=[Depends(authorised)])
    def run(set_name: str, run_id: str) -> dict[str, Any]:
        try:
            meta = records.run(set_name, run_id)
        except ValueError:
            meta = None
        if not meta:
            raise HTTPException(404, "There's no such run.")
        return {"run": meta, "events": records.events(set_name, run_id), "live": run_id in run_engine().live}

    @app.get("/api/approvals", dependencies=[Depends(authorised)])
    def approvals() -> dict[str, Any]:
        return {"pending": records.approvals("pending"), "recent": records.approvals(limit=50)}

    @app.post("/api/sets/{set_name}/approvals/{approval_id}", dependencies=[Depends(authorised)])
    def decide(set_name: str, approval_id: str, body: DecisionBody) -> dict[str, Any]:
        try:
            run_engine().decide(set_name, approval_id, body.approve, body.by)
        except RunError as error:
            raise problem(error) from None
        return {"decided": True}

    @app.get("/api/health", dependencies=[Depends(authorised)])
    async def health() -> dict[str, Any]:
        config = load()
        result: dict[str, Any] = {"live_runs": len(run_engine().live), "held": len(run_engine().holds)}
        providers = Providers(config.providers, state["client"])
        for name, adapter in providers.adapters.items():
            try:
                result[f"provider:{name}"] = await adapter.models()
            except Exception as error:
                result[f"provider:{name}"] = f"unreachable ({error.__class__.__name__})"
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
