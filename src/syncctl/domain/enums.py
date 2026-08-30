from enum import StrEnum


class IncrementalMode(StrEnum):
    """Supported ways to identify data changed since the previous run."""

    PRIMARY_KEY = "primary_key"
    COMPOSITE_WATERMARK = "composite_watermark"


class ErrorPolicy(StrEnum):
    """Configured reaction when a record cannot be transformed or validated."""

    FAIL_RUN = "fail_run"
    REPORT_AND_SKIP = "report_and_skip"


class RunStatus(StrEnum):
    """Lifecycle states for one synchronization run."""

    PENDING = "pending"
    VALIDATING = "validating"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Severity(StrEnum):
    """Severity assigned to a validation or execution issue."""

    WARNING = "warning"
    ERROR = "error"
