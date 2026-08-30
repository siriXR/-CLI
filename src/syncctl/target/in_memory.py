from __future__ import annotations

from collections.abc import Mapping
from threading import RLock
from typing import Any

from syncctl.contracts.sync import TargetConnector, TargetWriter
from syncctl.domain.models import JobSpec, RecordBatch, WriteResult
from syncctl.target.errors import TargetWriteError


class InMemoryTargetStore:
    """Thread-safe target-table state used to demonstrate atomic, idempotent upsert semantics."""

    def __init__(self) -> None:
        self._tables: dict[str, dict[str, dict[str, Any]]] = {}
        self._lock = RLock()

    def upsert_batch(
        self, table_name: str, unique_key: str, rows: list[Mapping[str, Any]]
    ) -> None:
        with self._lock:
            current_rows = self._tables.get(table_name, {})
            next_rows = {key: dict(row) for key, row in current_rows.items()}
            for row in rows:
                key = str(row[unique_key])
                next_rows[key] = {**next_rows.get(key, {}), **dict(row)}
            self._tables[table_name] = next_rows

    def snapshot(self, table_name: str) -> Mapping[str, Mapping[str, Any]]:
        with self._lock:
            return {
                key: dict(row)
                for key, row in self._tables.get(table_name, {}).items()
            }


class InMemoryTargetConnector(TargetConnector):
    """Creates concurrency-safe in-memory writers for local demonstrations and tests."""

    def __init__(self, store: InMemoryTargetStore) -> None:
        self._store = store

    def open_writer(self, job: JobSpec) -> TargetWriter:
        return InMemoryTargetWriter(self._store)


class InMemoryTargetWriter(TargetWriter):
    """Validates a whole batch, then atomically merges rows by the configured target unique key."""

    def __init__(self, store: InMemoryTargetStore) -> None:
        self._store = store

    def write_batch(self, job: JobSpec, batch: RecordBatch) -> WriteResult:
        if not batch.records:
            raise TargetWriteError("target writer does not accept an empty batch")
        rows = [record.payload for record in batch.records]
        self._validate_rows(rows, job.target_unique_key)
        self._store.upsert_batch(job.target_table, job.target_unique_key, rows)
        return WriteResult(
            run_id=batch.run_id,
            shard_id=batch.shard_id,
            records_written=len(batch.records),
            highest_committed_position=batch.records[-1].source_position,
        )

    def _validate_rows(self, rows: list[Mapping[str, Any]], unique_key: str) -> None:
        for index, row in enumerate(rows):
            value = row.get(unique_key)
            if value is None or value == "":
                raise TargetWriteError(
                    f"record {index} is missing target unique key: {unique_key}"
                )
