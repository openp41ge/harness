"""What the manager holds of runs, in memory only. The harness keeps no state about businesses'
agents, only its own config (the user's rule, 2026-12-24): each run's record is handed, event by
event, to the tool its agent names (record_to), and kept wherever, for as long as, and seen by
whoever its business decides. Here a run is held while it goes on, and for a few minutes after
so the panel can show how it ended; a restart forgets everything.
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


class Memory:
    def __init__(self, linger_seconds: float = 600):
        self.linger_seconds = linger_seconds
        self._runs: dict[str, dict[str, Any]] = {}  # id -> {"meta", "events", "ended"}
        self._approvals: dict[str, dict[str, Any]] = {}

    def _prune(self) -> None:
        cutoff = time.monotonic() - self.linger_seconds
        gone = [run_id for run_id, held in self._runs.items() if held["ended"] is not None and held["ended"] < cutoff]
        for run_id in gone:
            del self._runs[run_id]
        for approval_id in [a for a, approval in self._approvals.items() if approval["run"] not in self._runs]:
            del self._approvals[approval_id]

    # MARK: Runs

    def new_run(self, set_name: str, agent: str, trigger: str, message: str) -> dict[str, Any]:
        self._prune()
        run = {
            "id": new_id(), "set": set_name, "agent": agent, "trigger": trigger, "status": "starting",
            "started": now(), "finished": None, "first_message": message[:300],
            "counts": {"model_calls": 0, "tool_calls": 0, "held": 0, "flagged": 0, "refused": 0, "prompt_tokens": 0, "completion_tokens": 0},
            "error": None,
        }
        self._runs[run["id"]] = {"meta": run, "events": [], "ended": None}
        return run

    def append(self, run_id: str, event: dict[str, Any]) -> dict[str, Any]:
        event = {"at": now(), **event}
        self._runs[run_id]["events"].append(event)
        return event

    def ended(self, run_id: str) -> None:
        """The run is over: it's let go once it's lingered long enough."""
        if run_id in self._runs:
            self._runs[run_id]["ended"] = time.monotonic()

    def run(self, set_name: str, run_id: str) -> dict[str, Any] | None:
        self._prune()
        held = self._runs.get(run_id) if ID.match(run_id) else None
        return held["meta"] if held and held["meta"]["set"] == set_name else None

    def events(self, set_name: str, run_id: str) -> list[dict[str, Any]]:
        return list(self._runs[run_id]["events"]) if self.run(set_name, run_id) else []

    def runs(self, limit: int = 100) -> list[dict[str, Any]]:
        self._prune()
        found = sorted((held["meta"] for held in self._runs.values()), key=lambda run: run["started"], reverse=True)
        return found[:limit]

    # MARK: Approvals

    def save_approval(self, approval: dict[str, Any]) -> None:
        self._approvals[approval["id"]] = approval

    def approvals(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        self._prune()
        found = [a for a in self._approvals.values() if status is None or a["status"] == status]
        found.sort(key=lambda approval: approval["created"], reverse=True)
        return found[:limit]
