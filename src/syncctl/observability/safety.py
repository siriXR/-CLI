from __future__ import annotations

import re


_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key)\s*([=:])\s*([^\s,;]+)"
)
_CREDENTIAL_URL = re.compile(r"(://)([^\s/@:]+):([^\s/@]+)@")


def safe_error_summary(error: Exception) -> str:
    """Returns a bounded error description with common credential forms removed."""
    message = f"{type(error).__name__}: {error}".strip()
    message = _SENSITIVE_ASSIGNMENT.sub(r"\1\2[REDACTED]", message)
    message = _CREDENTIAL_URL.sub(r"\1[REDACTED]@", message)
    return message[:500]
