class SourceReadError(ValueError):
    """Raised when a source row cannot satisfy the configured incremental ordering contract."""
