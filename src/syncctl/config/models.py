from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from syncctl.domain.models import JobSpec


@dataclass(frozen=True, slots=True)
class LoadedConfiguration:
    """A fully parsed configuration file, indexed by reusable job identifier."""

    jobs: Mapping[str, JobSpec]

    def get_job(self, job_id: str) -> JobSpec | None:
        return self.jobs.get(job_id)
