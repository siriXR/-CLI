from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence, TypeAlias
from uuid import UUID

from syncctl.domain.enums import ErrorPolicy, IncrementalMode, RunStatus, Severity


@dataclass(frozen=True, slots=True)
class ConnectionRef:
    """A named database connection; secrets are referenced, never stored here."""

    name: str
    driver: str
    secret_reference: str


@dataclass(frozen=True, slots=True)
class FieldMapping:
    """Maps one source field to one target field with an optional conversion name."""

    source_field: str
    target_field: str
    conversion_name: str | None = None
    required: bool = False


@dataclass(frozen=True, slots=True)
class IncrementalConfig:
    """Configuration that defines the stable ordering of changed source records."""

    mode: IncrementalMode
    primary_key_field: str
    updated_at_field: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionOptions:
    """Operational limits for one job; interpretation belongs to later implementations."""

    batch_size: int
    max_concurrency: int
    queue_capacity: int
    timeout_seconds: int
    max_retry_attempts: int


@dataclass(frozen=True, slots=True)
class JobSpec:
    """Complete, validated-by-contract description of one reusable synchronization job."""

    job_id: str
    description: str
    source: ConnectionRef
    target: ConnectionRef
    source_table: str
    target_table: str
    target_unique_key: str
    incremental: IncrementalConfig
    field_mappings: Sequence[FieldMapping]
    execution: ExecutionOptions
    error_policy: ErrorPolicy
    configuration_version: str


@dataclass(frozen=True, slots=True)
class PrimaryKeyPosition:
    """Position for a table that only receives increasing primary keys."""

    primary_key_value: str


@dataclass(frozen=True, slots=True)
class CompositeWatermarkPosition:
    """Position for records ordered by update time and then primary key."""

    updated_at: datetime
    primary_key_value: str


SyncPosition: TypeAlias = PrimaryKeyPosition | CompositeWatermarkPosition


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """The last source position proven to be committed to the target."""

    job_id: str
    position: SyncPosition
    high_watermark: SyncPosition
    configuration_version: str
    committed_at: datetime


@dataclass(frozen=True, slots=True)
class CheckpointResetRequest:
    """An audited request to change a job's recovery position."""

    job_id: str
    new_position: SyncPosition
    configuration_version: str
    requested_by: str
    requested_at: datetime


@dataclass(frozen=True, slots=True)
class CheckpointAuditEvent:
    """An immutable record of a checkpoint advancement or an administrative reset."""

    event_id: int
    job_id: str
    action: str
    old_position: SyncPosition | None
    new_position: SyncPosition
    configuration_version: str
    actor: str
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class SyncPlan:
    """A read-only plan for one run, with fixed start and end boundaries."""

    run_id: UUID
    job_id: str
    start_position: SyncPosition | None
    high_watermark: SyncPosition | None
    shard_count: int
    has_work: bool = True
    ordering_fields: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class WatermarkSnapshot:
    """One immutable observation of source changes at the start of a run."""

    high_watermark: SyncPosition | None
    has_work: bool


@dataclass(frozen=True, slots=True)
class PlanPreview:
    """A read-only plan plus preflight warnings that users must see before execution."""

    plan: SyncPlan
    warnings: Sequence[Issue]


@dataclass(frozen=True, slots=True)
class Run:
    """Metadata and final counters for one concrete execution."""

    run_id: UUID
    job_id: str
    status: RunStatus
    started_at: datetime
    completed_at: datetime | None
    records_read: int
    records_written: int
    records_failed: int
    retry_count: int
    error_summary: str | None = None


@dataclass(frozen=True, slots=True)
class RunEvent:
    """A structured, payload-free observation emitted while a run progresses."""

    run_id: UUID
    job_id: str
    event_type: str
    occurred_at: datetime
    attributes: Mapping[str, str | int | float | bool | None]


@dataclass(frozen=True, slots=True)
class RecordEnvelope:
    """One source record plus the position that determines its replay order."""

    source_position: SyncPosition
    source_primary_key: str
    payload: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class RecordBatch:
    """An ordered group of source records belonging to one shard."""

    run_id: UUID
    shard_id: str
    records: Sequence[RecordEnvelope]


@dataclass(frozen=True, slots=True)
class TransformationResult:
    """Accepted transformed records plus structured reasons for rejected records."""

    accepted_batch: RecordBatch
    issues: Sequence[Issue]
    rejected_record_count: int


@dataclass(frozen=True, slots=True)
class WriteResult:
    """Result returned only after a target batch has been committed."""

    run_id: UUID
    shard_id: str
    records_written: int
    highest_committed_position: SyncPosition


@dataclass(frozen=True, slots=True)
class Issue:
    """A machine-readable validation or processing issue without sensitive values."""

    code: str
    message: str
    severity: Severity
    source_primary_key: str | None = None
    field_name: str | None = None


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Result of a validation pass before a job may run."""

    job_id: str
    issues: Sequence[Issue]
