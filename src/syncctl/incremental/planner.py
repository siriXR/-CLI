from __future__ import annotations

from uuid import UUID

from syncctl.contracts.incremental import SourceWatermarkReader
from syncctl.contracts.sync import SyncPlanner
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    Checkpoint,
    CompositeWatermarkPosition,
    JobSpec,
    PrimaryKeyPosition,
    SyncPlan,
    SyncPosition,
    WatermarkSnapshot,
)
from syncctl.incremental.errors import IncrementalStrategyError


class IncrementalPlanner(SyncPlanner):
    """Creates a fixed, stable range for either primary-key or composite-watermark jobs."""

    def __init__(self, watermark_reader: SourceWatermarkReader) -> None:
        self._watermark_reader = watermark_reader

    def plan(self, job: JobSpec, run_id: UUID, checkpoint: Checkpoint | None) -> SyncPlan:
        start_position = self._validate_checkpoint(job, checkpoint)
        snapshot = self._watermark_reader.capture(job, start_position)
        self._validate_snapshot(job, snapshot)
        return SyncPlan(
            run_id=run_id,
            job_id=job.job_id,
            start_position=start_position,
            high_watermark=snapshot.high_watermark,
            shard_count=1,
            has_work=snapshot.has_work,
            ordering_fields=self._ordering_fields(job),
        )

    def _validate_checkpoint(self, job: JobSpec, checkpoint: Checkpoint | None) -> SyncPosition | None:
        if checkpoint is None:
            return None
        if checkpoint.job_id != job.job_id:
            raise IncrementalStrategyError("checkpoint belongs to a different job")
        if checkpoint.configuration_version != job.configuration_version:
            raise IncrementalStrategyError(
                "checkpoint configuration version differs from the current job; reset or reinitialize explicitly"
            )
        self._validate_position_type(job, checkpoint.position, "checkpoint position")
        self._validate_position_type(job, checkpoint.high_watermark, "checkpoint high watermark")
        return checkpoint.position

    def _validate_snapshot(self, job: JobSpec, snapshot: WatermarkSnapshot) -> None:
        if snapshot.has_work and snapshot.high_watermark is None:
            raise IncrementalStrategyError("a non-empty source snapshot must include a high watermark")
        if snapshot.high_watermark is not None:
            self._validate_position_type(job, snapshot.high_watermark, "source high watermark")

    def _validate_position_type(
        self, job: JobSpec, position: SyncPosition, position_name: str
    ) -> None:
        if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
            if not isinstance(position, PrimaryKeyPosition):
                raise IncrementalStrategyError(
                    f"{position_name} must be a primary-key position for primary_key mode"
                )
            return
        if not isinstance(position, CompositeWatermarkPosition):
            raise IncrementalStrategyError(
                f"{position_name} must be an update-time and primary-key position for composite_watermark mode"
            )

    def _ordering_fields(self, job: JobSpec) -> tuple[str, ...]:
        if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
            return (job.incremental.primary_key_field,)
        updated_at_field = job.incremental.updated_at_field
        if updated_at_field is None:
            raise IncrementalStrategyError(
                "composite_watermark mode requires an updated_at_field"
            )
        return (updated_at_field, job.incremental.primary_key_field)
