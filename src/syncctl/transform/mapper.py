from __future__ import annotations

from dataclasses import replace

from syncctl.contracts.transform import RecordBatchTransformer, ValueConversionCatalog
from syncctl.domain.enums import ErrorPolicy, Severity
from syncctl.domain.models import Issue, JobSpec, RecordBatch, RecordEnvelope, TransformationResult
from syncctl.transform.errors import BatchTransformationError, ConversionError


class MappingBatchTransformer(RecordBatchTransformer):
    """Applies configured field mappings and rejects records that fail required or conversion rules."""

    def __init__(self, conversions: ValueConversionCatalog) -> None:
        self._conversions = conversions

    def transform(self, job: JobSpec, batch: RecordBatch) -> TransformationResult:
        accepted_records: list[RecordEnvelope] = []
        issues: list[Issue] = []
        rejected_record_count = 0

        for record in batch.records:
            mapped_record, record_issues = self._transform_record(job, record)
            if record_issues:
                rejected_record_count += 1
                issues.extend(record_issues)
                continue
            assert mapped_record is not None
            accepted_records.append(mapped_record)

        accepted_batch = replace(batch, records=accepted_records)
        if issues and job.error_policy is ErrorPolicy.FAIL_RUN:
            raise BatchTransformationError(batch, issues, rejected_record_count)
        return TransformationResult(accepted_batch, issues, rejected_record_count)

    def _transform_record(
        self, job: JobSpec, record: RecordEnvelope
    ) -> tuple[RecordEnvelope | None, list[Issue]]:
        target_payload: dict[str, object] = {}
        issues: list[Issue] = []
        for mapping in job.field_mappings:
            value = record.payload.get(mapping.source_field)
            if mapping.required and (value is None or value == ""):
                issues.append(
                    Issue(
                        code="REQUIRED_FIELD_MISSING",
                        message=f"required source field is missing: {mapping.source_field}",
                        severity=Severity.ERROR,
                        source_primary_key=record.source_primary_key,
                        field_name=mapping.source_field,
                    )
                )
                continue
            if value is not None and mapping.conversion_name is not None:
                try:
                    value = self._conversions.convert(mapping.conversion_name, value)
                except ConversionError:
                    issues.append(
                        Issue(
                            code="FIELD_CONVERSION_FAILED",
                            message=f"field conversion failed: {mapping.conversion_name}",
                            severity=Severity.ERROR,
                            source_primary_key=record.source_primary_key,
                            field_name=mapping.source_field,
                        )
                    )
                    continue
            target_payload[mapping.target_field] = value
        if issues:
            return None, issues
        return replace(record, payload=target_payload), []
