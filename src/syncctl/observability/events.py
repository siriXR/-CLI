from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from threading import Lock

from syncctl.domain.models import RunEvent


class InMemoryEventLogger:
    """Test and demonstration event sink that retains structured events in memory."""

    def __init__(self) -> None:
        self.events: list[RunEvent] = []

    def emit(self, event: RunEvent) -> None:
        self.events.append(event)


class JsonLineEventLogger:
    """Appends one payload-free structured event per line to a local JSON log file."""

    def __init__(self, log_path: str | Path) -> None:
        self._log_path = Path(log_path)
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

    def emit(self, event: RunEvent) -> None:
        serialized = json.dumps(asdict(event), default=str, ensure_ascii=False, sort_keys=True)
        with self._lock:
            with self._log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(serialized + "\n")
