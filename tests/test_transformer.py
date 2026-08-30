from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from syncctl.demo import build_demo_job
from syncctl.domain.enums import ErrorPolicy
from syncctl.domain.models import (
    CompositeWatermarkPosition,
    FieldMapping,
    RecordBatch,
    RecordEnvelope,
)
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.errors import BatchTransformationError
from syncctl.transform.mapper import MappingBatchTransformer


class MappingBatchTransformerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job = build_demo_job()
        self.position = CompositeWatermarkPosition(
            datetime(2026, 8, 30, tzinfo=timezone.utc), "1"
        )
        self.batch = RecordBatch(
            UUID("00000000-0000-0000-0000-000000000001"),
            "shard-0",
            [RecordEnvelope(self.position, "1", {"id": "1", "amount": "12"})],
        )
        self.transformer = MappingBatchTransformer(BuiltinConversionCatalog())

    def test_maps_and_converts_a_record(self) -> None:
        job = replace(
            self.job,
            field_mappings=[
                FieldMapping("id", "target_id", required=True),
                FieldMapping("amount", "target_amount", "string_to_integer", required=True),
            ],
        )

        result = self.transformer.transform(job, self.batch)

        self.assertEqual([], result.issues)
        self.assertEqual(
            {"target_id": "1", "target_amount": 12},
            result.accepted_batch.records[0].payload,
        )

    def test_fail_run_rejects_batch_when_required_value_is_missing(self) -> None:
        invalid_batch = replace(
            self.batch,
            records=[RecordEnvelope(self.position, "1", {"id": "1"})],
        )
        job = replace(
            self.job,
            field_mappings=[FieldMapping("amount", "amount", required=True)],
        )
        with self.assertRaises(BatchTransformationError) as error:
            self.transformer.transform(job, invalid_batch)
        self.assertEqual("REQUIRED_FIELD_MISSING", error.exception.issues[0].code)
        self.assertEqual("1", error.exception.issues[0].source_primary_key)

    def test_report_and_skip_keeps_valid_records_and_reports_invalid_ones(self) -> None:
        valid = RecordEnvelope(self.position, "1", {"id": "1", "amount": 10})
        invalid = RecordEnvelope(
            CompositeWatermarkPosition(self.position.updated_at, "2"), "2", {"id": "2"}
        )
        batch = replace(self.batch, records=[valid, invalid])
        job = replace(
            self.job,
            error_policy=ErrorPolicy.REPORT_AND_SKIP,
            field_mappings=[FieldMapping("amount", "amount", required=True)],
        )

        result = self.transformer.transform(job, batch)

        self.assertEqual(1, result.rejected_record_count)
        self.assertEqual(["1"], [record.source_primary_key for record in result.accepted_batch.records])
        self.assertEqual("2", result.issues[0].source_primary_key)

    def test_unknown_conversion_is_a_structured_failure(self) -> None:
        job = replace(
            self.job,
            field_mappings=[FieldMapping("amount", "amount", "unsupported", required=True)],
        )
        with self.assertRaises(BatchTransformationError) as error:
            self.transformer.transform(job, self.batch)
        self.assertEqual("FIELD_CONVERSION_FAILED", error.exception.issues[0].code)
