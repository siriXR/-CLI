from __future__ import annotations

from syncctl.domain.models import Issue, RecordBatch


class ConversionError(ValueError):
    """Raised when a named conversion cannot safely produce the target value."""


class BatchTransformationError(ValueError):
    """Raised when fail_run policy rejects one or more records in a batch."""

    def __init__(self, batch: RecordBatch, issues: list[Issue], rejected_record_count: int) -> None:
        super().__init__("batch transformation failed")
        self.batch = batch
        self.issues = issues
        self.rejected_record_count = rejected_record_count
