"""The tool server images the harness pulled, so it can remove each once nothing needs it (the
user's choice, 2026-12-27): an apply that names a new digest leaves the old image on the host, and
these add up. Only images the harness itself pulled are listed, so nothing else on the host (models,
the deployment's own images) is ever removed. The list is the harness's own state, in its state
folder (`pulled.json`), never a business's data."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

log = logging.getLogger("harness.images")


class Pulled:
    def __init__(self, state_dir: Path | None):
        self.path = state_dir / "pulled.json" if state_dir else None
        self.lock = threading.Lock()
        self.memory: list[str] = []

    def _read(self) -> list[str]:
        if self.path is None:
            return list(self.memory)
        try:
            data = json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return []
        return [ref for ref in data if isinstance(ref, str)] if isinstance(data, list) else []

    def _write(self, refs: list[str]) -> None:
        if self.path is None:
            self.memory = refs
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(refs, indent=1) + "\n")
        temporary.replace(self.path)

    def list(self) -> list[str]:
        with self.lock:
            return self._read()

    def add(self, ref: str) -> None:
        with self.lock:
            refs = self._read()
            if ref not in refs:
                self._write([*refs, ref])

    def tidy(self, named: Iterable[str], remove: Callable[[str], bool]) -> list[str]:
        """Removes each image it pulled that no tool server names now, if remove can (it says False
        while a container still uses one, which is tried again next time). Says which went."""
        named = set(named)
        gone: list[str] = []
        with self.lock:
            refs = self._read()
            kept = []
            for ref in refs:
                if ref in named:
                    kept.append(ref)
                    continue
                try:
                    removed = remove(ref)
                except Exception:
                    log.exception("Couldn't remove image %s", ref)
                    removed = False
                (gone if removed else kept).append(ref)
            if kept != refs:
                self._write(kept)
        return gone
