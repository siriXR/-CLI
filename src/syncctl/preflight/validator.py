from __future__ import annotations

from collections.abc import Sequence

from syncctl.config.errors import SecretReferenceError
from syncctl.config.secrets import EnvironmentSecretResolver
from syncctl.contracts.preflight import ConversionCatalog, DatabaseInspector
from syncctl.contracts.sync import JobValidator
from syncctl.domain.enums import IncrementalMode, Severity
from syncctl.domain.models import ConnectionRef, Issue, JobSpec, ValidationReport
from syncctl.domain.schema import ColumnSchema, TableSchema


class PreflightValidator(JobValidator):
    """Checks a job's runtime prerequisites without reading business rows or writing targets."""

    def __init__(
        self,
        inspector: DatabaseInspector,
        secret_resolver: EnvironmentSecretResolver,
        conversions: ConversionCatalog,
    ) -> None:
        self._inspector = inspector
        self._secret_resolver = secret_resolver
        self._conversions = conversions

    def validate(self, job: JobSpec) -> ValidationReport:
        issues: list[Issue] = []
        source_secret = self._resolve_secret(job.source, issues)
        target_secret = self._resolve_secret(job.target, issues)

        source_table = self._inspect_table(
            job.source, source_secret, job.source_table, "source", issues
        )
        target_table = self._inspect_table(
            job.target, target_secret, job.target_table, "target", issues
        )

        if source_table is not None:
            self._validate_source_fields(job, source_table, issues)
            self._validate_source_index(job, source_secret, issues)
        if target_table is not None:
            self._validate_target_key(job, target_table, target_secret, issues)
        if source_table is not None and target_table is not None:
            self._validate_mappings(job, source_table, target_table, issues)

        return ValidationReport(job_id=job.job_id, issues=issues)

    def _resolve_secret(self, connection: ConnectionRef, issues: list[Issue]) -> str | None:
        try:
            return self._secret_resolver.resolve(connection.secret_reference)
        except SecretReferenceError as error:
            issues.append(
                Issue(
                    code="SECRET_UNAVAILABLE",
                    message=f"connection '{connection.name}' cannot resolve its secret: {error}",
                    severity=Severity.ERROR,
                )
            )
            return None

    def _inspect_table(
        self,
        connection: ConnectionRef,
        secret: str | None,
        table_name: str,
        role: str,
        issues: list[Issue],
    ) -> TableSchema | None:
        if secret is None:
            return None
        issues.extend(self._inspector.check_connection(connection, secret))
        table = self._inspector.describe_table(connection, secret, table_name)
        if table is None:
            issues.append(
                Issue(
                    code="TABLE_NOT_FOUND",
                    message=f"{role} table does not exist or is not accessible: {table_name}",
                    severity=Severity.ERROR,
                )
            )
        return table

    def _validate_source_fields(
        self, job: JobSpec, source: TableSchema, issues: list[Issue]
    ) -> None:
        self._require_column(source, job.incremental.primary_key_field, "source primary key", issues)
        if job.incremental.mode is IncrementalMode.COMPOSITE_WATERMARK:
            assert job.incremental.updated_at_field is not None
            self._require_column(
                source, job.incremental.updated_at_field, "source update timestamp", issues
            )

    def _validate_source_index(
        self, job: JobSpec, secret: str | None, issues: list[Issue]
    ) -> None:
        if secret is None:
            return
        fields = [job.incremental.primary_key_field]
        if job.incremental.mode is IncrementalMode.COMPOSITE_WATERMARK:
            assert job.incremental.updated_at_field is not None
            fields = [job.incremental.updated_at_field, job.incremental.primary_key_field]
        if not self._inspector.has_index(job.source, secret, job.source_table, fields):
            issues.append(
                Issue(
                    code="INCREMENTAL_INDEX_RECOMMENDED",
                    message=(
                        f"source table '{job.source_table}' has no index matching "
                        f"the incremental order: {', '.join(fields)}"
                    ),
                    severity=Severity.WARNING,
                )
            )

    def _validate_target_key(
        self, job: JobSpec, target: TableSchema, secret: str | None, issues: list[Issue]
    ) -> None:
        self._require_column(target, job.target_unique_key, "target unique key", issues)
        if secret is not None and not self._inspector.has_unique_index(
            job.target, secret, job.target_table, job.target_unique_key
        ):
            issues.append(
                Issue(
                    code="TARGET_UNIQUE_INDEX_REQUIRED",
                    message=(
                        f"target table '{job.target_table}' needs a unique index on "
                        f"'{job.target_unique_key}' for idempotent upsert"
                    ),
                    severity=Severity.ERROR,
                )
            )

    def _validate_mappings(
        self, job: JobSpec, source: TableSchema, target: TableSchema, issues: list[Issue]
    ) -> None:
        for mapping in job.field_mappings:
            source_column = self._require_column(source, mapping.source_field, "source field", issues)
            target_column = self._require_column(target, mapping.target_field, "target field", issues)
            if source_column is None or target_column is None:
                continue
            if source_column.data_type.lower() == target_column.data_type.lower():
                continue
            if mapping.conversion_name and self._conversions.supports(
                mapping.conversion_name, source_column.data_type, target_column.data_type
            ):
                continue
            conversion_message = (
                "declare a supported conversion" if mapping.conversion_name is None else "fix conversion"
            )
            issues.append(
                Issue(
                    code="INCOMPATIBLE_FIELD_TYPES",
                    message=(
                        f"mapping '{mapping.source_field}' ({source_column.data_type}) to "
                        f"'{mapping.target_field}' ({target_column.data_type}) is incompatible; "
                        f"{conversion_message}"
                    ),
                    severity=Severity.ERROR,
                    field_name=mapping.source_field,
                )
            )

    def _require_column(
        self, table: TableSchema, column_name: str, role: str, issues: list[Issue]
    ) -> ColumnSchema | None:
        column = table.columns.get(column_name)
        if column is None:
            issues.append(
                Issue(
                    code="COLUMN_NOT_FOUND",
                    message=f"{role} column does not exist in '{table.table_name}': {column_name}",
                    severity=Severity.ERROR,
                    field_name=column_name,
                )
            )
        return column
