class CheckpointRepositoryError(RuntimeError):
    """Raised when a checkpoint operation would make recovery state unsafe."""
