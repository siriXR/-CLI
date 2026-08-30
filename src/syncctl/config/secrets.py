from __future__ import annotations

import os
import re
from collections.abc import Mapping

from syncctl.config.errors import SecretReferenceError

ENV_REFERENCE_PREFIX = "env:"
_ENVIRONMENT_VARIABLE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EnvironmentSecretResolver:
    """Resolves secrets from process environment variables without logging their values."""

    def __init__(self, environment: Mapping[str, str] | None = None) -> None:
        self._environment = os.environ if environment is None else environment

    def validate_reference(self, reference: str) -> None:
        if not reference.startswith(ENV_REFERENCE_PREFIX):
            raise SecretReferenceError(
                "secret_reference must use the env:VARIABLE_NAME format; literal secrets are forbidden"
            )
        variable_name = reference.removeprefix(ENV_REFERENCE_PREFIX)
        if not _ENVIRONMENT_VARIABLE_PATTERN.fullmatch(variable_name):
            raise SecretReferenceError("secret reference contains an invalid environment variable name")

    def resolve(self, reference: str) -> str:
        self.validate_reference(reference)
        variable_name = reference.removeprefix(ENV_REFERENCE_PREFIX)
        value = self._environment.get(variable_name)
        if value is None or not value.strip():
            raise SecretReferenceError(
                f"required environment secret is not set: {variable_name}"
            )
        return value
