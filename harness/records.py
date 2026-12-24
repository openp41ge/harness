"""What the manager keeps, per credential set and out of every agent's reach: each run's events
as append-only JSONL, a summary of each run, and approvals.

    <data>/sets/<set>/runs/<run>.jsonl     every event, in order
    <data>/sets/<set>/runs/<run>.json      the run's summary (status, counts)
    <data>/sets/<set>/approvals/<id>.json  held actions and what was decided
"""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


def _check(*parts: str) -> None:
    for part in parts:
        if not ID.match(part):
            raise ValueError(f"Not an id: {part!r}")


def _write_atomic(path: Path, data: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(temporary, path)


class Records:
    def __init__(self, root: Path):
        self.root = root

    def _runs(self, set_name: str) -> Path:
        _check(set_name)
        folder = self.root / "sets" / set_name / "runs"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _approvals(self, set_name: str) -> Path:
        _check(set_name)
        folder = self.root / "sets" / set_name / "approvals"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # MARK: Runs

    def new_run(self, set_name: str, agent: str, trigger: str, message: str) -> dict[str, Any]:
        run = {
            "id": new_id(), "set": set_name, "agent": agent, "trigger": trigger, "status": "starting",
            "started": now(), "finished": None, "first_message": message[:300],
            "counts": {"model_calls": 0, "tool_calls": 0, "held": 0, "flagged": 0, "refused": 0, "prompt_tokens": 0, "completion_tokens": 0},
            "error": None,
        }
        self.save_run(run)
        return run

    def save_run(self, run: dict[str, Any]) -> None:
        _check(run["id"])
        _write_atomic(self._runs(run["set"]) / f"{run['id']}.json", run)

    def append(self, set_name: str, run_id: str, event: dict[str, Any]) -> dict[str, Any]:
        _check(run_id)
        event = {"at": now(), **event}
        with open(self._runs(set_name) / f"{run_id}.jsonl", "a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def run(self, set_name: str, run_id: str) -> dict[str, Any] | None:
        _check(run_id)
        path = self._runs(set_name) / f"{run_id}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def events(self, set_name: str, run_id: str) -> list[dict[str, Any]]:
        _check(run_id)
        path = self._runs(set_name) / f"{run_id}.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def runs(self, limit: int = 100) -> list[dict[str, Any]]:
        found = []
        sets = self.root / "sets"
        for path in sets.glob("*/runs/*.json") if sets.exists() else []:
            try:
                found.append(json.loads(path.read_text()))
            except (OSError, json.JSONDecodeError):
                continue
        found.sort(key=lambda run: run["started"], reverse=True)
        return found[:limit]

    def mark_interrupted(self) -> None:
        """Runs a restart cut short: their containers and holds are gone with the old manager."""
        for run in self.runs(limit=100_000):
            if run["status"] in ("starting", "running", "idle", "waiting"):
                run.update(status="interrupted", finished=now(), error="The manager restarted.")
                self.save_run(run)
        sets = self.root / "sets"
        for path in sets.glob("*/approvals/*.json") if sets.exists() else []:
            approval = json.loads(path.read_text())
            if approval["status"] == "pending":
                approval.update(status="expired", decided=now(), decided_by="restart")
                _write_atomic(path, approval)

    # MARK: Approvals

    def save_approval(self, approval: dict[str, Any]) -> None:
        _check(approval["id"])
        _write_atomic(self._approvals(approval["set"]) / f"{approval['id']}.json", approval)

    def approvals(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        found = []
        sets = self.root / "sets"
        for path in sets.glob("*/approvals/*.json") if sets.exists() else []:
            approval = json.loads(path.read_text())
            if status is None or approval["status"] == status:
                found.append(approval)
        found.sort(key=lambda approval: approval["created"], reverse=True)
        return found[:limit]
