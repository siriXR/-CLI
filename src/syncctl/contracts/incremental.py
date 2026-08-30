from __future__ import annotations

from typing import Protocol

from syncctl.domain.models import JobSpec, SyncPosition, WatermarkSnapshot


class SourceWatermarkReader(Protocol):
    """Reads a source's change boundary once, before any record batches are transferred."""

    def capture(self, job: JobSpec, start_position: SyncPosition | None) -> WatermarkSnapshot:
        ...
