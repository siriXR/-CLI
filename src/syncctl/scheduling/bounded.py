from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from threading import BoundedSemaphore

from syncctl.domain.models import WriteResult


@dataclass(frozen=True, slots=True)
class ScheduledWrite:
    """One submitted write and its source-order sequence number."""

    sequence_number: int
    future: Future[WriteResult]


class BoundedWriteScheduler:
    """Runs I/O-bound writes concurrently while blocking producers at a configured capacity."""

    def __init__(self, max_workers: int, max_queued_batches: int) -> None:
        if max_workers <= 0:
            raise ValueError("max_workers must be positive")
        if max_queued_batches < 0:
            raise ValueError("max_queued_batches must not be negative")
        self._capacity = max_workers + max_queued_batches
        self._permits = BoundedSemaphore(self._capacity)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="syncctl-target-write",
        )
        self._next_sequence = 0
        self._closed = False

    @property
    def capacity(self) -> int:
        """Maximum running plus queued writes allowed before producer backpressure."""

        return self._capacity

    def submit(self, operation: Callable[[], WriteResult]) -> ScheduledWrite:
        """Blocks when capacity is exhausted, applying backpressure to the source-reading thread."""

        if self._closed:
            raise RuntimeError("scheduler is closed")
        self._permits.acquire()
        try:
            future = self._executor.submit(operation)
        except Exception:
            self._permits.release()
            raise
        future.add_done_callback(lambda _: self._permits.release())
        scheduled = ScheduledWrite(self._next_sequence, future)
        self._next_sequence += 1
        return scheduled

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._executor.shutdown(wait=True, cancel_futures=False)

    def __enter__(self) -> BoundedWriteScheduler:
        return self

    def __exit__(self, exception_type, exception, traceback) -> None:
        self.close()
