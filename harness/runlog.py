"""The harness's log of runs: who, what and when of each ended run, kept for a number of days
(HARNESS_RUN_LOG_DAYS, 30 by default; the user's choice, 2026-12-26), so the panel can say what ran
after a run's conversation has gone.

Only the harness's own operational facts (the user's rule, 2026-12-26: the harness keeps no
businesses' or people's data, but may keep its own state): which agent ran, what started it, when,
how it ended, on which model, and its counts, and for each approval when it was held, which
policies held it, what was decided, by whom and when. Never anything a run read or said: no
messages, thinking, tool arguments or results, replies, the reviewer's reasons or error text (an
error can quote data). Those went to the business's own record (record_to).

One JSON line a run, in runs.jsonl beside state.json, readable only by its owner.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FIELDS = ("id", "set", "agent", "trigger", "status", "started", "finished", "model", "counts", "approvals")
COUNTS = ("model_calls", "tool_calls", "held", "flagged", "refused", "prompt_tokens", "completion_tokens")
APPROVAL = ("held", "kind", "policies", "status", "by", "decided")


def entry(meta: dict[str, Any], model: str, approvals: list[dict[str, Any]]) -> dict[str, Any]:
    """A run's line: only the fields named here, whatever else its metadata holds."""
    return {
        "id": meta["id"], "set": meta["set"], "agent": meta["agent"], "trigger": meta["trigger"],
        "status": meta["status"], "started": meta["started"], "finished": meta.get("finished"), "model": model,
        "counts": {key: int(meta["counts"].get(key, 0)) for key in COUNTS},
        "approvals": [{key: a.get(key) for key in APPROVAL} for a in approvals],
    }


def parse(stamp: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None
    except ValueError:
        return None


class RunLog:
    def __init__(self, folder: Path | None, days: int = 30):
        """Kept in `folder` (runs.jsonl), or nowhere with None or 0 days."""
        if days < 0:
            raise ValueError("The run log keeps runs for 0 days or more.")
        self.days = days
        self.path = folder / "runs.jsonl" if folder and days else None
        self.lock = threading.Lock()
        self.kept: list[dict[str, Any]] = []
        if self.path and self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue  # (a line cut off by a crash)
                if isinstance(item, dict) and set(item) <= set(FIELDS) and "id" in item:
                    self.kept.append(item)
            self._prune(write=True)

    def _prune(self, write: bool = False) -> bool:
        """Lets go of runs past the limit, writing the file again if any went (or if asked).
        Says whether it wrote it."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.days)
        kept = [item for item in self.kept if (parse(item.get("started")) or cutoff) > cutoff]
        if not write and len(kept) == len(self.kept):
            return False
        self.kept = kept
        self._write()
        return True

    def _write(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text("".join(json.dumps(item, sort_keys=True) + "\n" for item in self.kept))
        temporary.chmod(0o600)
        temporary.replace(self.path)

    def add(self, item: dict[str, Any]) -> None:
        """A run ended: its line is added, and those past the limit go."""
        if not self.path:
            return
        with self.lock:
            again = any(kept["id"] == item["id"] for kept in self.kept)
            self.kept = [kept for kept in self.kept if kept["id"] != item["id"]] + [item]
            if self._prune(write=again):
                return  # (written whole, this run with it)
            with self.path.open("a") as log:
                log.write(json.dumps(item, sort_keys=True) + "\n")
            self.path.chmod(0o600)

    def runs(self, limit: int = 500) -> list[dict[str, Any]]:
        """The runs logged, newest first."""
        with self.lock:
            self._prune()
            return sorted(self.kept, key=lambda item: item.get("started") or "", reverse=True)[:limit]

    def run(self, set_name: str, run_id: str) -> dict[str, Any] | None:
        with self.lock:
            return next((item for item in self.kept if item["id"] == run_id and item["set"] == set_name), None)
