from __future__ import annotations

from syncctl.contracts.transform import BatchErrorReporter
from syncctl.domain.models import Issue, JobSpec, RecordBatch


class InMemoryBatchErrorReporter(BatchErrorReporter):
    """Collects structured error metadata for demonstrations and tests; it never stores payload values."""

    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def report(self, job: JobSpec, batch: RecordBatch, issues: list[Issue]) -> None:
        self.issues.extend(issues)
