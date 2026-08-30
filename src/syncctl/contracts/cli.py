from __future__ import annotations

from typing import Protocol
from uuid import UUID

from syncctl.domain.models import Checkpoint, PlanPreview, Run, ValidationReport


class CliApplicationService(Protocol):
    """Use cases exposed to the command-line adapter."""

    def validate_job(self, job_name: str) -> ValidationReport:
        ...

    def plan_job(self, job_name: str) -> PlanPreview:
        ...

    def synchronize_job(self, job_name: str) -> Run:
        ...

    def get_run(self, run_id: UUID) -> Run | None:
        ...

    def get_checkpoint(self, job_name: str) -> Checkpoint | None:
        ...

    def reset_checkpoint(self, job_name: str, position_text: str) -> Checkpoint:
        ...
