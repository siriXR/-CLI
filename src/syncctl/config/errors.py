class ConfigurationError(ValueError):
    """Raised when a configuration file cannot safely form a JobSpec."""


class SecretReferenceError(ValueError):
    """Raised when a secret reference is unsafe, unsupported, or unavailable."""
