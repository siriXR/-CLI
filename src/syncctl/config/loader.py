from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from syncctl.config.errors import ConfigurationError
from syncctl.config.models import LoadedConfiguration
from syncctl.config.secrets import EnvironmentSecretResolver
from syncctl.domain.enums import ErrorPolicy, IncrementalMode
from syncctl.domain.models import (
    ConnectionRef,
    ExecutionOptions,
    FieldMapping,
    IncrementalConfig,
    JobSpec,
)

MAXIMUM_CONFIGURATION_BYTES = 1_048_576


class JsonConfigurationLoader:
    """Loads JSON jobs and converts them into strongly typed domain data structures."""

    def __init__(self, secret_resolver: EnvironmentSecretResolver | None = None) -> None:
        self._secret_resolver = secret_resolver or EnvironmentSecretResolver()

    def load(self, path: Path) -> LoadedConfiguration:
        self._ensure_json_file(path)
        document = self._read_document(path)
        root = self._require_mapping(document, "root")
        connections = self._parse_connections(root.get("connections"))
        jobs_value = root.get("jobs")
        if not isinstance(jobs_value, list) or not jobs_value:
            raise ConfigurationError("jobs must be a non-empty array")

        jobs: dict[str, JobSpec] = {}
        for index, job_value in enumerate(jobs_value):
            job = self._parse_job(self._require_mapping(job_value, f"jobs[{index}]"), connections)
            if job.job_id in jobs:
                raise ConfigurationError(f"duplicate job_id: {job.job_id}")
            jobs[job.job_id] = job
        return LoadedConfiguration(jobs=jobs)

    def _ensure_json_file(self, path: Path) -> None:
        if path.suffix.lower() != ".json":
            raise ConfigurationError("MVP accepts JSON configuration files; YAML support is not enabled")
        if not path.is_file():
            raise ConfigurationError(f"configuration file does not exist: {path}")
        if path.stat().st_size > MAXIMUM_CONFIGURATION_BYTES:
            raise ConfigurationError("configuration file exceeds the 1 MiB safety limit")

    def _read_document(self, path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ConfigurationError(f"invalid JSON configuration: {error.msg}") from error
        except OSError as error:
            raise ConfigurationError(f"unable to read configuration file: {path}") from error

    def _parse_connections(self, value: Any) -> dict[str, ConnectionRef]:
        raw_connections = self._require_mapping(value, "connections")
        connections: dict[str, ConnectionRef] = {}
        for name, raw_connection in raw_connections.items():
            connection_name = self._require_non_empty_string(name, "connection name")
            connection = self._require_mapping(raw_connection, f"connections.{connection_name}")
            secret_reference = self._require_non_empty_string(
                connection.get("secret_reference"),
                f"connections.{connection_name}.secret_reference",
            )
            self._secret_resolver.validate_reference(secret_reference)
            connections[connection_name] = ConnectionRef(
                name=connection_name,
                driver=self._require_non_empty_string(
                    connection.get("driver"), f"connections.{connection_name}.driver"
                ),
                secret_reference=secret_reference,
            )
        if not connections:
            raise ConfigurationError("connections must not be empty")
        return connections

    def _parse_job(self, value: Mapping[str, Any], connections: Mapping[str, ConnectionRef]) -> JobSpec:
        job_id = self._require_non_empty_string(value.get("job_id"), "job_id")
        source = self._connection_reference(value.get("source"), "source", connections)
        target = self._connection_reference(value.get("target"), "target", connections)
        incremental = self._parse_incremental(value.get("incremental"))
        mappings = self._parse_mappings(value.get("field_mappings"))
        execution = self._parse_execution(value.get("execution"))
        return JobSpec(
            job_id=job_id,
            description=self._require_non_empty_string(value.get("description"), "description"),
            source=source,
            target=target,
            source_table=self._require_non_empty_string(value.get("source_table"), "source_table"),
            target_table=self._require_non_empty_string(value.get("target_table"), "target_table"),
            target_unique_key=self._require_non_empty_string(
                value.get("target_unique_key"), "target_unique_key"
            ),
            incremental=incremental,
            field_mappings=mappings,
            execution=execution,
            error_policy=self._parse_enum(ErrorPolicy, value.get("error_policy"), "error_policy"),
            configuration_version=self._require_non_empty_string(
                value.get("configuration_version"), "configuration_version"
            ),
        )

    def _connection_reference(
        self, value: Any, field_name: str, connections: Mapping[str, ConnectionRef]
    ) -> ConnectionRef:
        connection_name = self._require_non_empty_string(value, field_name)
        connection = connections.get(connection_name)
        if connection is None:
            raise ConfigurationError(f"{field_name} references an unknown connection: {connection_name}")
        return connection

    def _parse_incremental(self, value: Any) -> IncrementalConfig:
        raw_incremental = self._require_mapping(value, "incremental")
        mode = self._parse_enum(IncrementalMode, raw_incremental.get("mode"), "incremental.mode")
        updated_at = raw_incremental.get("updated_at_field")
        if updated_at is not None:
            updated_at = self._require_non_empty_string(updated_at, "incremental.updated_at_field")
        if mode is IncrementalMode.COMPOSITE_WATERMARK and updated_at is None:
            raise ConfigurationError(
                "incremental.updated_at_field is required for composite_watermark mode"
            )
        return IncrementalConfig(
            mode=mode,
            primary_key_field=self._require_non_empty_string(
                raw_incremental.get("primary_key_field"), "incremental.primary_key_field"
            ),
            updated_at_field=updated_at,
        )

    def _parse_mappings(self, value: Any) -> list[FieldMapping]:
        if not isinstance(value, list) or not value:
            raise ConfigurationError("field_mappings must be a non-empty array")
        mappings: list[FieldMapping] = []
        for index, raw_mapping in enumerate(value):
            mapping = self._require_mapping(raw_mapping, f"field_mappings[{index}]")
            conversion = mapping.get("conversion_name")
            if conversion is not None:
                conversion = self._require_non_empty_string(
                    conversion, f"field_mappings[{index}].conversion_name"
                )
            required = mapping.get("required", False)
            if not isinstance(required, bool):
                raise ConfigurationError(f"field_mappings[{index}].required must be boolean")
            mappings.append(
                FieldMapping(
                    source_field=self._require_non_empty_string(
                        mapping.get("source_field"), f"field_mappings[{index}].source_field"
                    ),
                    target_field=self._require_non_empty_string(
                        mapping.get("target_field"), f"field_mappings[{index}].target_field"
                    ),
                    conversion_name=conversion,
                    required=required,
                )
            )
        return mappings

    def _parse_execution(self, value: Any) -> ExecutionOptions:
        execution = self._require_mapping(value, "execution")
        return ExecutionOptions(
            batch_size=self._positive_integer(execution.get("batch_size"), "execution.batch_size"),
            max_concurrency=self._positive_integer(
                execution.get("max_concurrency"), "execution.max_concurrency"
            ),
            queue_capacity=self._positive_integer(
                execution.get("queue_capacity"), "execution.queue_capacity"
            ),
            timeout_seconds=self._positive_integer(
                execution.get("timeout_seconds"), "execution.timeout_seconds"
            ),
            max_retry_attempts=self._non_negative_integer(
                execution.get("max_retry_attempts"), "execution.max_retry_attempts"
            ),
        )

    def _parse_enum(self, enum_type: type[Any], value: Any, field_name: str) -> Any:
        try:
            return enum_type(self._require_non_empty_string(value, field_name))
        except ValueError as error:
            choices = ", ".join(member.value for member in enum_type)
            raise ConfigurationError(f"{field_name} must be one of: {choices}") from error

    def _require_mapping(self, value: Any, field_name: str) -> Mapping[str, Any]:
        if not isinstance(value, dict):
            raise ConfigurationError(f"{field_name} must be an object")
        return value

    def _require_non_empty_string(self, value: Any, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(f"{field_name} must be a non-empty string")
        return value

    def _positive_integer(self, value: Any, field_name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ConfigurationError(f"{field_name} must be a positive integer")
        return value

    def _non_negative_integer(self, value: Any, field_name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ConfigurationError(f"{field_name} must be a non-negative integer")
        return value
