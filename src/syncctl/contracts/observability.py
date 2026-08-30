from typing import Protocol

from syncctl.domain.models import RunEvent


class EventLogger(Protocol):
    """Records structured operational events without receiving source or target payloads."""

    def emit(self, event: RunEvent) -> None:
        ...
