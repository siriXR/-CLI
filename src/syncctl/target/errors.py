class TargetWriteError(ValueError):
    """Raised when a target batch cannot be atomically committed with its configured unique key."""
