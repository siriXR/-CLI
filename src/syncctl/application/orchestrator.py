from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID, uuid4

from syncctl.application.errors import JobNotFoundError, PreflightBlockedError
from syncctl.contracts.cli import CliApplicationService
from syncctl.contracts.sync import (
    CheckpointRepository,
    JobValidator,
    RunRepository,
    SyncOrchestrator,
    SyncPlanner,
)
from syncctl.domain.enums import IncrementalMode, Severity
from syncctl.domain.models import (
    Checkpoint,
    CheckpointResetRequest,
    CompositeWatermarkPosition,
    JobSpec,
    PlanPreview,
    PrimaryKeyPosition,
    Run,
    SyncPosition,
    ValidationReport,
)


class JobCatalog(Protocol):
    """Finds loaded JobSpecs by the name used in CLI commands."""

    def get_job(self, job_id: str) -> JobSpec | None:
        ...


class OperatorIdentity(Protocol):
    """Supplies an auditable identity for high-risk administrative operations."""

    def current_operator(self) -> str:
        ...


class TaskOrchestrator(CliApplicationService):
    """Coordinates lookup, preflight, planning, execution, status, and checkpoint administration."""

    def __init__(
        self,
        jobs: JobCatalog,
        validator: JobValidator,
        planner: SyncPlanner,
        engine: SyncOrchestrator,
        checkpoints: CheckpointRepository,
        runs: RunRepository,
        operator_identity: OperatorIdentity,
    ) -> None:
        self._jobs = jobs
        self._validator = validator
        self._planner = planner
        self._engine = engine
        self._checkpoints = checkpoints
        self._runs = runs
        self._operator_identity = operator_identity

    def validate_job(self, job_name: str) -> ValidationReport:
        return self._validator.validate(self._get_job(job_name))

    def plan_job(self, job_name: str) -> PlanPreview:
        job = self._get_job(job_name)
        report = self._validator.validate(job)
        self._raise_if_blocked(report)
        plan = self._planner.plan(job, uuid4(), self._checkpoints.get_latest(job.job_id))
        warnings = [issue for issue in report.issues if issue.severity is Severity.WARNING]
        return PlanPreview(plan=plan, warnings=warnings)

    def synchronize_job(self, job_name: str) -> Run:
        return self._engine.synchronize(self._get_job(job_name))

    def get_run(self, run_id: UUID) -> Run | None:
        return self._runs.get(run_id)

    def get_checkpoint(self, job_name: str) -> Checkpoint | None:
        return self._checkpoints.get_latest(self._get_job(job_name).job_id)

    def reset_checkpoint(self, job_name: str, position_text: str) -> Checkpoint:
        job = self._get_job(job_name)
        request = CheckpointResetRequest(
            job_id=job.job_id,
            new_position=self._parse_position(job, position_text),
            configuration_version=job.configuration_version,
            requested_by=self._operator_identity.current_operator(),
            requested_at=datetime.now(timezone.utc),
        )
        return self._checkpoints.reset(request)

    def _get_job(self, job_name: str) -> JobSpec:
        job = self._jobs.get_job(job_name)
        if job is None:
            raise JobNotFoundError(f"job not found: {job_name}")
        return job

    def _raise_if_blocked(self, report: ValidationReport) -> None:
        errors = [issue.code for issue in report.issues if issue.severity is Severity.ERROR]
        if errors:
            raise PreflightBlockedError(
                f"cannot create a sync plan because preflight failed: {', '.join(errors)}"
            )

    def _parse_position(self, job: JobSpec, text: str) -> SyncPosition:
        if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
            if not text.strip():
                raise ValueError("checkpoint position must not be empty")
            return PrimaryKeyPosition(primary_key_value=text)

        timestamp_text, separator, primary_key = text.partition("|")
        if not separator or not timestamp_text or not primary_key:
            raise ValueError(
                "composite checkpoint position must use ISO-8601 timestamp|primary-key"
            )
        try:
            timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("composite checkpoint timestamp must be ISO-8601") from error
        if timestamp.tzinfo is None:
            raise ValueError("composite checkpoint timestamp must include a timezone")
        return CompositeWatermarkPosition(updated_at=timestamp, primary_key_value=primary_key)
