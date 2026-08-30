"""Durable implementations of the checkpoint repository contract."""

from syncctl.checkpoint.sqlite import SqliteCheckpointRepository

__all__ = ["SqliteCheckpointRepository"]
