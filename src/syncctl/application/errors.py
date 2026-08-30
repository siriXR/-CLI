class ApplicationError(RuntimeError):
    """Base error that can be rendered safely by the command-line adapter."""


class JobNotFoundError(ApplicationError):
    """Raised when a requested job identifier is absent from loaded configuration."""


class PreflightBlockedError(ApplicationError):
    """Raised when blocking preflight issues make planning unsafe."""
