from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol
from uuid import UUID

from syncctl.domain.models import (
    Checkpoint,
    CheckpointResetRequest,
    JobSpec,
    RecordBatch,
    Run,
    SyncPlan,
    ValidationReport,
    WriteResult,
)


class JobValidator(Protocol):
    """Checks a job without changing source, target, or checkpoint data."""

    def validate(self, job: JobSpec) -> ValidationReport:
        ...


class SyncPlanner(Protocol):
    """Creates the fixed boundaries and shard plan for one run."""

    def plan(self, job: JobSpec, run_id: UUID, checkpoint: Checkpoint | None) -> SyncPlan:
        ...


class SourceReader(Protocol):
    """Streams ordered source batches for an already-created synchronization plan."""

    def read_batches(self, job: JobSpec, plan: SyncPlan) -> Iterator[RecordBatch]:
        ...


class SourceConnector(Protocol):
    """Opens a reader for one supported source database technology."""

    def open_reader(self, job: JobSpec) -> SourceReader:
        ...


class TargetWriter(Protocol):
    """Commits one batch idempotently and concurrently; implementations must pass timeout_seconds to their database driver."""

    def write_batch(self, job: JobSpec, batch: RecordBatch) -> WriteResult:
        ...


class TargetConnector(Protocol):
    """Opens a writer for one supported target database technology."""

    def open_writer(self, job: JobSpec) -> TargetWriter:
        ...


class CheckpointRepository(Protocol):
    """Persists safe recovery positions and their audit trail."""

    def get_latest(self, job_id: str) -> Checkpoint | None:
        ...

    def commit(self, job: JobSpec, plan: SyncPlan, result: WriteResult) -> Checkpoint:
        ...

    def reset(self, request: CheckpointResetRequest) -> Checkpoint:
        ...


class RunRepository(Protocol):
    """Stores observable lifecycle data for each synchronization run."""

    def create(self, run: Run) -> Run:
        ...

    def update(self, run: Run) -> Run:
        ...

    def get(self, run_id: UUID) -> Run | None:
        ...


class JobLock(Protocol):
    """Prevents two active runs from advancing the same job checkpoint."""

    def acquire(self, job_id: str, run_id: UUID) -> None:
        ...

    def release(self, job_id: str, run_id: UUID) -> None:
        ...


class SyncOrchestrator(Protocol):
    """Coordinates validation, planning, reading, writing, and final run status."""

    def synchronize(self, job: JobSpec) -> Run:
        ...
