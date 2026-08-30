class IncrementalStrategyError(ValueError):
    """Raised when a checkpoint or source watermark violates a job's increment contract."""
