"""Bounded retry policy for explicitly transient synchronization failures."""

from syncctl.retry.executor import RetryExecutor, RetryOutcome

__all__ = ["RetryExecutor", "RetryOutcome"]
