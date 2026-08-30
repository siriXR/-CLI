from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from time import sleep
from typing import Generic, TypeVar

from syncctl.retry.errors import TransientSyncError


Result = TypeVar("Result")


@dataclass(frozen=True, slots=True)
class RetryOutcome(Generic[Result]):
    """A successful operation result plus the number of transient failures before it."""

    value: Result
    retry_count: int


class RetryExecutor:
    """Retries only explicitly transient failures, using a finite exponential backoff."""

    def __init__(
        self,
        max_retry_attempts: int,
        base_delay_seconds: float = 0.1,
        maximum_delay_seconds: float = 5.0,
        sleeper: Callable[[float], None] = sleep,
    ) -> None:
        if max_retry_attempts < 0:
            raise ValueError("max_retry_attempts must not be negative")
        if base_delay_seconds <= 0 or maximum_delay_seconds <= 0:
            raise ValueError("retry delays must be positive")
        self._max_retry_attempts = max_retry_attempts
        self._base_delay_seconds = base_delay_seconds
        self._maximum_delay_seconds = maximum_delay_seconds
        self._sleeper = sleeper

    def execute(self, operation: Callable[[], Result]) -> RetryOutcome[Result]:
        retries = 0
        while True:
            try:
                return RetryOutcome(value=operation(), retry_count=retries)
            except Exception as error:
                if not self._is_retryable(error) or retries >= self._max_retry_attempts:
                    raise
                self._sleeper(self._delay_for(retries))
                retries += 1

    def _is_retryable(self, error: Exception) -> bool:
        return isinstance(error, (ConnectionError, TimeoutError, TransientSyncError))

    def _delay_for(self, retry_index: int) -> float:
        return min(
            self._base_delay_seconds * (2**retry_index),
            self._maximum_delay_seconds,
        )
