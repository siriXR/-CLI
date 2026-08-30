from __future__ import annotations

import unittest

from syncctl.config.secrets import EnvironmentSecretResolver
from syncctl.contracts.preflight import ConversionCatalog, DatabaseInspector
from syncctl.demo import build_demo_job
from syncctl.domain.enums import Severity
from syncctl.domain.models import ConnectionRef, Issue
from syncctl.domain.schema import ColumnSchema, TableSchema
from syncctl.preflight.validator import PreflightValidator


class FakeInspector(DatabaseInspector):
    def __init__(self, source: TableSchema, target: TableSchema) -> None:
        self.source = source
        self.target = target
        self.source_index_exists = True
        self.target_unique_index_exists = True

    def check_connection(self, connection: ConnectionRef, secret: str) -> list[Issue]:
        return []

    def describe_table(
        self, connection: ConnectionRef, secret: str, table_name: str
    ) -> TableSchema | None:
        return self.source if connection.name == "demo-source" else self.target

    def has_index(
        self, connection: ConnectionRef, secret: str, table_name: str, fields: list[str]
    ) -> bool:
        return self.source_index_exists

    def has_unique_index(
        self, connection: ConnectionRef, secret: str, table_name: str, field: str
    ) -> bool:
        return self.target_unique_index_exists


class FakeConversions(ConversionCatalog):
    def supports(self, conversion_name: str, source_type: str, target_type: str) -> bool:
        return conversion_name == "integer_to_decimal" and source_type == "INTEGER" and target_type == "DECIMAL"


def schema(table_name: str, columns: dict[str, str]) -> TableSchema:
    return TableSchema(
        table_name,
        {name: ColumnSchema(name, data_type, False) for name, data_type in columns.items()},
    )


class PreflightValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = schema("orders", {"id": "TEXT", "amount": "INTEGER", "updated_at": "TIMESTAMP"})
        self.target = schema("orders_copy", {"id": "TEXT", "amount": "INTEGER", "updated_at": "TIMESTAMP"})
        self.inspector = FakeInspector(self.source, self.target)
        self.validator = PreflightValidator(
            self.inspector,
            EnvironmentSecretResolver({"SOURCE": "source-secret", "TARGET": "target-secret"}),
            FakeConversions(),
        )

    def demo_job_with_env_secrets(self):
        job = build_demo_job()
        from dataclasses import replace

        return replace(
            job,
            source=ConnectionRef("demo-source", "memory", "env:SOURCE"),
            target=ConnectionRef("demo-target", "memory", "env:TARGET"),
        )

    def test_valid_job_has_no_error_issues(self) -> None:
        report = self.validator.validate(self.demo_job_with_env_secrets())
        self.assertFalse(any(issue.severity is Severity.ERROR for issue in report.issues))

    def test_missing_unique_index_is_a_blocking_error(self) -> None:
        self.inspector.target_unique_index_exists = False
        report = self.validator.validate(self.demo_job_with_env_secrets())
        self.assertIn("TARGET_UNIQUE_INDEX_REQUIRED", {issue.code for issue in report.issues})

    def test_missing_source_incremental_index_is_a_warning(self) -> None:
        self.inspector.source_index_exists = False
        report = self.validator.validate(self.demo_job_with_env_secrets())
        self.assertIn("INCREMENTAL_INDEX_RECOMMENDED", {issue.code for issue in report.issues})
        self.assertFalse(any(issue.severity is Severity.ERROR for issue in report.issues))

    def test_type_mismatch_without_conversion_is_a_blocking_error(self) -> None:
        self.target = schema("orders_copy", {"id": "TEXT", "amount": "DECIMAL", "updated_at": "TIMESTAMP"})
        self.inspector.target = self.target
        report = self.validator.validate(self.demo_job_with_env_secrets())
        self.assertIn("INCOMPATIBLE_FIELD_TYPES", {issue.code for issue in report.issues})

    def test_unavailable_secret_does_not_reveal_a_secret_value(self) -> None:
        validator = PreflightValidator(
            self.inspector,
            EnvironmentSecretResolver({"SOURCE": "source-secret"}),
            FakeConversions(),
        )
        report = validator.validate(self.demo_job_with_env_secrets())
        messages = " ".join(issue.message for issue in report.issues)
        self.assertIn("SECRET_UNAVAILABLE", {issue.code for issue in report.issues})
        self.assertNotIn("source-secret", messages)
