from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from itertools import islice
from typing import Any

from syncctl.contracts.sync import SourceConnector, SourceReader
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    CompositeWatermarkPosition,
    JobSpec,
    PrimaryKeyPosition,
    RecordBatch,
    RecordEnvelope,
    SyncPlan,
    SyncPosition,
    WatermarkSnapshot,
)
from syncctl.source.errors import SourceReadError


class InMemorySourceConnector(SourceConnector):
    """A deterministic source adapter for local demonstrations and tests, not a production database driver."""

    def __init__(self, tables: Mapping[str, Sequence[Mapping[str, Any]]]) -> None:
        self._tables = tables

    def open_reader(self, job: JobSpec) -> SourceReader:
        rows = self._tables.get(job.source_table)
        if rows is None:
            raise SourceReadError(f"source table has no in-memory dataset: {job.source_table}")
        return InMemorySourceReader(rows)


class InMemorySourceReader(SourceReader):
    """Filters, stably orders, and yields bounded batches according to a fixed SyncPlan."""

    def __init__(self, rows: Sequence[Mapping[str, Any]]) -> None:
        self._rows = rows

    def read_batches(self, job: JobSpec, plan: SyncPlan) -> Iterator[RecordBatch]:
        if not plan.has_work:
            return
        if plan.high_watermark is None:
            raise SourceReadError("a plan with work must include a fixed high watermark")

        positions_and_rows = [(self._position_for(job, row), row) for row in self._rows]
        positions_and_rows.sort(key=lambda item: self._sort_key(item[0]))
        eligible = (
            (position, row)
            for position, row in positions_and_rows
            if self._is_within_plan(position, plan)
        )
        while batch_rows := list(islice(eligible, job.execution.batch_size)):
            records = [
                RecordEnvelope(
                    source_position=position,
                    source_primary_key=position.primary_key_value,
                    payload=dict(row),
                )
                for position, row in batch_rows
            ]
            yield RecordBatch(run_id=plan.run_id, shard_id="shard-0", records=records)

    def _position_for(self, job: JobSpec, row: Mapping[str, Any]) -> SyncPosition:
        primary_key = row.get(job.incremental.primary_key_field)
        if primary_key is None or str(primary_key) == "":
            raise SourceReadError(
                f"source row is missing primary key field: {job.incremental.primary_key_field}"
            )
        primary_key_value = str(primary_key)
        if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
            return PrimaryKeyPosition(primary_key_value)

        updated_at_field = job.incremental.updated_at_field
        if updated_at_field is None:
            raise SourceReadError("composite_watermark mode requires an updated_at_field")
        return CompositeWatermarkPosition(
            updated_at=self._timestamp(row.get(updated_at_field), updated_at_field),
            primary_key_value=primary_key_value,
        )

    def _timestamp(self, value: Any, field_name: str) -> datetime:
        if isinstance(value, datetime):
            timestamp = value
        elif isinstance(value, str):
            try:
                timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as error:
                raise SourceReadError(f"source field '{field_name}' is not ISO-8601 datetime") from error
        else:
            raise SourceReadError(f"source field '{field_name}' must be a datetime or ISO-8601 string")
        if timestamp.tzinfo is None:
            raise SourceReadError(f"source field '{field_name}' must include timezone information")
        return timestamp

    def _is_within_plan(self, position: SyncPosition, plan: SyncPlan) -> bool:
        assert plan.high_watermark is not None
        self._require_matching_position_type(position, plan.high_watermark)
        if plan.start_position is not None:
            self._require_matching_position_type(position, plan.start_position)
            if self._compare(position, plan.start_position) <= 0:
                return False
        return self._compare(position, plan.high_watermark) <= 0

    def _require_matching_position_type(self, left: SyncPosition, right: SyncPosition) -> None:
        if type(left) is not type(right):
            raise SourceReadError("source row position does not match the incremental plan position type")

    def _compare(self, left: SyncPosition, right: SyncPosition) -> int:
        left_key = self._sort_key(left)
        right_key = self._sort_key(right)
        return (left_key > right_key) - (left_key < right_key)

    def _sort_key(self, position: SyncPosition) -> tuple[Any, ...]:
        if isinstance(position, PrimaryKeyPosition):
            return (self._primary_key_sort_value(position.primary_key_value),)
        return (position.updated_at, self._primary_key_sort_value(position.primary_key_value))

    def _primary_key_sort_value(self, value: str) -> tuple[int, Any]:
        try:
            return (0, Decimal(value))
        except InvalidOperation:
            return (1, value)


class InMemorySourceWatermarkReader:
    """Captures one deterministic source upper bound for the local in-memory demonstration."""

    def __init__(self, tables: Mapping[str, Sequence[Mapping[str, Any]]]) -> None:
        self._tables = tables

    def capture(self, job: JobSpec, start_position: SyncPosition | None) -> WatermarkSnapshot:
        rows = self._tables.get(job.source_table)
        if rows is None:
            raise SourceReadError(f"source table has no in-memory dataset: {job.source_table}")
        reader = InMemorySourceReader(rows)
        positions = [reader._position_for(job, row) for row in rows]
        positions.sort(key=reader._sort_key)
        if start_position is not None:
            positions = [
                position
                for position in positions
                if reader._compare(position, start_position) > 0
            ]
        return WatermarkSnapshot(
            high_watermark=None if not positions else positions[-1],
            has_work=bool(positions),
        )
