from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from syncctl.demo import build_demo_job
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    CompositeWatermarkPosition,
    PrimaryKeyPosition,
    SyncPlan,
)
from syncctl.source.errors import SourceReadError
from syncctl.source.in_memory import InMemorySourceConnector, InMemorySourceReader


class InMemorySourceReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.run_id = UUID("00000000-0000-0000-0000-000000000001")
        self.job = replace(build_demo_job(), execution=replace(build_demo_job().execution, batch_size=1))
        self.base_time = datetime(2026, 8, 30, 8, 0, tzinfo=timezone.utc)

    def composite_plan(self, start_id: str, end_id: str) -> SyncPlan:
        start = CompositeWatermarkPosition(self.base_time, start_id)
        end = CompositeWatermarkPosition(self.base_time, end_id)
        return SyncPlan(self.run_id, self.job.job_id, start, end, 1, True, ("updated_at", "id"))

    def test_reads_only_the_fixed_composite_range_in_stable_order_and_batches(self) -> None:
        rows = [
            {"id": "3", "amount": 30, "updated_at": self.base_time},
            {"id": "1", "amount": 10, "updated_at": self.base_time},
            {"id": "2", "amount": 20, "updated_at": self.base_time},
            {"id": "4", "amount": 40, "updated_at": self.base_time},
        ]
        batches = list(InMemorySourceReader(rows).read_batches(self.job, self.composite_plan("1", "3")))

        self.assertEqual(2, len(batches))
        self.assertEqual(["2", "3"], [batch.records[0].source_primary_key for batch in batches])
        self.assertEqual([self.run_id, self.run_id], [batch.run_id for batch in batches])

    def test_empty_plan_returns_no_batches(self) -> None:
        plan = SyncPlan(self.run_id, self.job.job_id, None, None, 1, False, ("updated_at", "id"))
        self.assertEqual([], list(InMemorySourceReader([]).read_batches(self.job, plan)))

    def test_primary_key_mode_compares_numeric_keys_as_numeric_order(self) -> None:
        job = replace(
            self.job,
            incremental=replace(
                self.job.incremental,
                mode=IncrementalMode.PRIMARY_KEY,
                updated_at_field=None,
            ),
        )
        plan = SyncPlan(
            self.run_id,
            job.job_id,
            PrimaryKeyPosition("2"),
            PrimaryKeyPosition("10"),
            1,
            True,
            ("id",),
        )
        rows = [{"id": "10", "amount": 10}, {"id": "2", "amount": 2}, {"id": "3", "amount": 3}]

        batches = list(InMemorySourceReader(rows).read_batches(job, plan))

        self.assertEqual(["3", "10"], [record.source_primary_key for batch in batches for record in batch.records])

    def test_rejects_timestamp_without_timezone(self) -> None:
        rows = [{"id": "1", "amount": 10, "updated_at": "2026-08-30T08:00:00"}]
        with self.assertRaisesRegex(SourceReadError, "timezone"):
            list(InMemorySourceReader(rows).read_batches(self.job, self.composite_plan("0", "2")))

    def test_connector_returns_reader_for_configured_source_table(self) -> None:
        connector = InMemorySourceConnector({"orders": []})
        self.assertIsInstance(connector.open_reader(self.job), InMemorySourceReader)
