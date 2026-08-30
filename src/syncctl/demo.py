"""Small in-memory demonstration of the synchronization engine."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from syncctl.application.engine import SyncEngine
from syncctl.domain.enums import ErrorPolicy, IncrementalMode, RunStatus
from syncctl.domain.models import (
    Checkpoint,
    CheckpointResetRequest,
    CompositeWatermarkPosition,
    ConnectionRef,
    ExecutionOptions,
    FieldMapping,
    IncrementalConfig,
    Issue,
    JobSpec,
    RecordBatch,
    RecordEnvelope,
    Run,
    SyncPlan,
    ValidationReport,
    WriteResult,
)
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.mapper import MappingBatchTransformer
from syncctl.transform.reporter import InMemoryBatchErrorReporter


class DemoValidator:
    def validate(self, job: JobSpec) -> ValidationReport:
        return ValidationReport(job_id=job.job_id, issues=[])


class DemoPlanner:
    def __init__(self, high_watermark: CompositeWatermarkPosition) -> None:
        self._high_watermark = high_watermark

    def plan(
        self, job: JobSpec, run_id: UUID, checkpoint: Checkpoint | None
    ) -> SyncPlan:
        return SyncPlan(
            run_id=run_id,
            job_id=job.job_id,
            start_position=None if checkpoint is None else checkpoint.position,
            high_watermark=self._high_watermark,
            shard_count=1,
        )


class DemoReader:
    def __init__(self, batches: list[RecordBatch]) -> None:
        self._batches = batches

    def read_batches(self, job: JobSpec, plan: SyncPlan) -> Iterator[RecordBatch]:
        for batch in self._batches:
            yield replace(batch, run_id=plan.run_id)


class DemoSourceConnector:
    def __init__(self, reader: DemoReader) -> None:
        self._reader = reader

    def open_reader(self, job: JobSpec) -> DemoReader:
        return self._reader


class DemoWriter:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, object]] = {}

    def write_batch(self, job: JobSpec, batch: RecordBatch) -> WriteResult:
        for record in batch.records:
            self.rows[record.source_primary_key] = dict(record.payload)
        return WriteResult(
            run_id=batch.run_id,
            shard_id=batch.shard_id,
            records_written=len(batch.records),
            highest_committed_position=batch.records[-1].source_position,
        )


class DemoTargetConnector:
    def __init__(self, writer: DemoWriter) -> None:
        self._writer = writer

    def open_writer(self, job: JobSpec) -> DemoWriter:
        return self._writer


class DemoCheckpointRepository:
    def __init__(self) -> None:
        self.checkpoints: dict[str, Checkpoint] = {}

    def get_latest(self, job_id: str) -> Checkpoint | None:
        return self.checkpoints.get(job_id)

    def commit(self, job: JobSpec, plan: SyncPlan, result: WriteResult) -> Checkpoint:
        checkpoint = Checkpoint(
            job_id=job.job_id,
            position=result.highest_committed_position,
            high_watermark=plan.high_watermark,
            configuration_version=job.configuration_version,
            committed_at=datetime.now(timezone.utc),
        )
        self.checkpoints[job.job_id] = checkpoint
        return checkpoint

    def reset(self, request: CheckpointResetRequest) -> Checkpoint:
        checkpoint = Checkpoint(
            job_id=request.job_id,
            position=request.new_position,
            high_watermark=request.new_position,
            configuration_version=request.configuration_version,
            committed_at=request.requested_at,
        )
        self.checkpoints[request.job_id] = checkpoint
        return checkpoint


class DemoRunRepository:
    def __init__(self) -> None:
        self.runs: dict[UUID, Run] = {}

    def create(self, run: Run) -> Run:
        self.runs[run.run_id] = run
        return run

    def update(self, run: Run) -> Run:
        self.runs[run.run_id] = run
        return run

    def get(self, run_id: UUID) -> Run | None:
        return self.runs.get(run_id)


class DemoJobLock:
    def __init__(self) -> None:
        self._locked_job_ids: set[str] = set()

    def acquire(self, job_id: str, run_id: UUID) -> None:
        if job_id in self._locked_job_ids:
            raise RuntimeError(f"job is already running: {job_id}")
        self._locked_job_ids.add(job_id)

    def release(self, job_id: str, run_id: UUID) -> None:
        self._locked_job_ids.discard(job_id)


def build_demo_job() -> JobSpec:
    return JobSpec(
        job_id="orders-demo",
        description="Copy sample orders into an in-memory target.",
        source=ConnectionRef("demo-source", "memory", "not-used"),
        target=ConnectionRef("demo-target", "memory", "not-used"),
        source_table="orders",
        target_table="orders_copy",
        target_unique_key="id",
        incremental=IncrementalConfig(
            mode=IncrementalMode.COMPOSITE_WATERMARK,
            primary_key_field="id",
            updated_at_field="updated_at",
        ),
        field_mappings=[FieldMapping("id", "id"), FieldMapping("amount", "amount")],
        execution=ExecutionOptions(100, 1, 1, 30, 0),
        error_policy=ErrorPolicy.FAIL_RUN,
        configuration_version="v1",
    )


def main() -> None:
    position = CompositeWatermarkPosition(
        updated_at=datetime(2026, 8, 30, tzinfo=timezone.utc),
        primary_key_value="2",
    )
    first_position = replace(position, primary_key_value="1")
    run_id = UUID("00000000-0000-0000-0000-000000000001")
    batches = [
        RecordBatch(
            run_id=run_id,
            shard_id="shard-0",
            records=[
                RecordEnvelope(first_position, "1", {"id": "1", "amount": 10}),
                RecordEnvelope(position, "2", {"id": "2", "amount": 20}),
            ],
        )
    ]
    writer = DemoWriter()
    engine = SyncEngine(
        validator=DemoValidator(),
        planner=DemoPlanner(position),
        source_connector=DemoSourceConnector(DemoReader(batches)),
        target_connector=DemoTargetConnector(writer),
        checkpoint_repository=DemoCheckpointRepository(),
        run_repository=DemoRunRepository(),
        job_lock=DemoJobLock(),
        transformer=MappingBatchTransformer(BuiltinConversionCatalog()),
        error_reporter=InMemoryBatchErrorReporter(),
    )
    run = engine.synchronize(build_demo_job())
    print(f"status={run.status}; read={run.records_read}; written={run.records_written}")


if __name__ == "__main__":
    main()
