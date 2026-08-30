from __future__ import annotations

from typing import Any, Protocol

from syncctl.domain.models import Issue, JobSpec, RecordBatch, TransformationResult


class RecordBatchTransformer(Protocol):
    """Maps and validates a source batch before target writing."""

    def transform(self, job: JobSpec, batch: RecordBatch) -> TransformationResult:
        ...


class BatchErrorReporter(Protocol):
    """Persists or forwards rejected-record details without exposing sensitive payload values."""

    def report(self, job: JobSpec, batch: RecordBatch, issues: list[Issue]) -> None:
        ...


class ValueConversionCatalog(Protocol):
    """Provides named value conversions and their metadata compatibility checks."""

    def supports(self, conversion_name: str, source_type: str, target_type: str) -> bool:
        ...

    def convert(self, conversion_name: str, value: Any) -> Any:
        ...
