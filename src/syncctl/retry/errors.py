class TransientSyncError(RuntimeError):
    """A connector may raise this when retrying the same idempotent operation is safe."""
