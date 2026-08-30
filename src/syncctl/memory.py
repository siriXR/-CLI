"""Local fixture adapters used to execute a complete CLI demonstration without a database server."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from syncctl.config.errors import ConfigurationError
from syncctl.config.models import LoadedConfiguration
from syncctl.contracts.preflight import DatabaseInspector
from syncctl.domain.enums import Severity
from syncctl.domain.models import ConnectionRef, Issue
from syncctl.domain.schema import ColumnSchema, TableSchema
from syncctl.runtime import RuntimeIntegrations
from syncctl.source.in_memory import InMemorySourceConnector, InMemorySourceWatermarkReader
from syncctl.target.in_memory import InMemoryTargetConnector, InMemoryTargetStore


class MemoryFixtureInspector(DatabaseInspector):
    """Answers preflight metadata checks from declared fixture schemas, never from business rows."""

    def __init__(
        self,
        source_connection_names: set[str],
        source_schemas: Mapping[str, TableSchema],
        target_schemas: Mapping[str, TableSchema],
    ) -> None:
        self._source_connection_names = source_connection_names
        self._source_schemas = source_schemas
        self._target_schemas = target_schemas

    def check_connection(self, connection: ConnectionRef, secret: str) -> Sequence[Issue]:
        if connection.driver == "memory":
            return []
        return [
            Issue(
                code="MEMORY_FIXTURE_DRIVER_REQUIRED",
                message=f"memory fixture cannot serve driver '{connection.driver}'",
                severity=Severity.ERROR,
            )
        ]

    def describe_table(
        self, connection: ConnectionRef, secret: str, table_name: str
    ) -> TableSchema | None:
        schemas = (
            self._source_schemas
            if connection.name in self._source_connection_names
            else self._target_schemas
        )
        return schemas.get(table_name)

    def has_index(
        self, connection: ConnectionRef, secret: str, table_name: str, fields: Sequence[str]
    ) -> bool:
        table = self._source_schemas.get(table_name)
        return table is not None and all(field in table.columns for field in fields)

    def has_unique_index(
        self, connection: ConnectionRef, secret: str, table_name: str, field: str
    ) -> bool:
        table = self._target_schemas.get(table_name)
        return table is not None and field in table.columns


def build_memory_integrations(
    configuration: LoadedConfiguration, fixture_path: Path
) -> RuntimeIntegrations:
    """Loads explicitly provided fixture data and returns memory-only connector implementations."""
    document = _load_document(fixture_path)
    source_tables = _parse_source_tables(document.get("source_tables"))
    source_schemas = _parse_schemas(document.get("source_schemas"), "source_schemas")
    target_schemas = _parse_schemas(document.get("target_schemas"), "target_schemas")
    source_connections = {job.source.name for job in configuration.jobs.values()}
    return RuntimeIntegrations(
        inspector=MemoryFixtureInspector(source_connections, source_schemas, target_schemas),
        watermark_reader=InMemorySourceWatermarkReader(source_tables),
        source_connector=InMemorySourceConnector(source_tables),
        target_connector=InMemoryTargetConnector(InMemoryTargetStore()),
    )


def _load_document(path: Path) -> Mapping[str, Any]:
    if not path.is_file():
        raise ConfigurationError(f"memory fixture file does not exist: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ConfigurationError(f"invalid memory fixture JSON: {error.msg}") from error
    if not isinstance(value, dict):
        raise ConfigurationError("memory fixture root must be an object")
    return value


def _parse_source_tables(value: Any) -> Mapping[str, Sequence[Mapping[str, Any]]]:
    if not isinstance(value, dict):
        raise ConfigurationError("memory fixture source_tables must be an object")
    tables: dict[str, Sequence[Mapping[str, Any]]] = {}
    for name, rows in value.items():
        if not isinstance(name, str) or not isinstance(rows, list):
            raise ConfigurationError("each memory source table must have a string name and array rows")
        if not all(isinstance(row, dict) for row in rows):
            raise ConfigurationError(f"memory source table '{name}' contains a non-object row")
        tables[name] = rows
    return tables


def _parse_schemas(value: Any, label: str) -> Mapping[str, TableSchema]:
    if not isinstance(value, dict):
        raise ConfigurationError(f"memory fixture {label} must be an object")
    tables: dict[str, TableSchema] = {}
    for table_name, table_value in value.items():
        if not isinstance(table_name, str) or not isinstance(table_value, dict):
            raise ConfigurationError(f"memory fixture {label} contains an invalid table")
        columns_value = table_value.get("columns")
        if not isinstance(columns_value, dict) or not columns_value:
            raise ConfigurationError(f"memory fixture {label}.{table_name}.columns must be an object")
        columns: dict[str, ColumnSchema] = {}
        for column_name, column_value in columns_value.items():
            if not isinstance(column_name, str) or not isinstance(column_value, dict):
                raise ConfigurationError(f"memory fixture {label}.{table_name} contains an invalid column")
            data_type = column_value.get("data_type")
            nullable = column_value.get("nullable", False)
            if not isinstance(data_type, str) or not data_type or not isinstance(nullable, bool):
                raise ConfigurationError(f"memory fixture {label}.{table_name}.{column_name} has invalid metadata")
            columns[column_name] = ColumnSchema(column_name, data_type, nullable)
        tables[table_name] = TableSchema(table_name, columns)
    return tables
