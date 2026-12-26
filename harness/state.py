"""The manager's own running state, kept on the host so a restart can pick up where it left off: which
runs are live (each one's id, set, agent, trigger, and how many of its events were recorded), when
each schedule last fired, and the runs held while it drained for a deploy.

Never anything a run read or said (the user's rule, 2026-12-26: the harness keeps no businesses' or
people's data, as it works for several businesses and personal tasks, but may keep its own
temporary state): no messages, replies, tool calls, results or held approvals. Those stay in the
manager's memory, and go to each business's own record.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class State:
    def __init__(self, folder: Path | None = None):
        """Kept in `folder` (state.json, readable only by its owner), or in memory only with None."""
        self.path = folder / "state.json" if folder else None
        self.lock = threading.Lock()
        self.data: dict[str, Any] = {"live": {}, "fired": {}, "held": []}
        if self.path and self.path.exists():
            try:
                kept = json.loads(self.path.read_text())
                self.data.update({k: kept[k] for k in self.data if isinstance(kept.get(k), type(self.data[k]))})
            except ValueError:
                pass  # (unreadable: started afresh, as a first start is)

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(self.data, indent=1))
        part.chmod(0o600)
        part.replace(self.path)

    # MARK: Live runs

    def run_started(self, run_id: str, set_name: str, agent_id: str, trigger: str, started: str = "", model: str = "") -> None:
        with self.lock:
            self.data["live"][run_id] = {"set": set_name, "agent": agent_id, "trigger": trigger, "seq": 0, "started": started, "model": model}
            self._save()

    def run_recorded(self, run_id: str, next_seq: int) -> None:
        """How many of its events its record has: an `interrupted` end, after a restart, comes next."""
        with self.lock:
            if run_id in self.data["live"]:
                self.data["live"][run_id]["seq"] = next_seq
                self._save()

    def run_ended(self, run_id: str) -> None:
        with self.lock:
            if self.data["live"].pop(run_id, None) is not None:
                self._save()

    def take_cut_off(self) -> dict[str, dict[str, Any]]:
        """The runs that were live when the manager last stopped, as it starts: they were cut off."""
        with self.lock:
            cut, self.data["live"] = self.data["live"], {}
            self._save()
            return cut

    # MARK: Schedules

    def fired(self, set_name: str, agent_id: str, when: datetime) -> None:
        with self.lock:
            self.data["fired"][f"{set_name}/{agent_id}"] = when.isoformat()
            self._save()

    def last_fired(self, set_name: str, agent_id: str) -> datetime | None:
        value = self.data["fired"].get(f"{set_name}/{agent_id}")
        return datetime.fromisoformat(value) if value else None

    def hold(self, set_name: str, agent_id: str, due: datetime) -> None:
        """A run that came due while the manager drained: started once it's back."""
        with self.lock:
            self.data["held"].append({"set": set_name, "agent": agent_id, "due": due.isoformat()})
            self._save()

    def take_held(self) -> list[dict[str, str]]:
        with self.lock:
            held, self.data["held"] = self.data["held"], []
            self._save()
            return held
