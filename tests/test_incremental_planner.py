from __future__ import annotations

import unittest
from datetime import datetime, timezone
from uuid import UUID

from syncctl.demo import build_demo_job
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    Checkpoint,
    CompositeWatermarkPosition,
    PrimaryKeyPosition,
    WatermarkSnapshot,
)
from syncctl.incremental.errors import IncrementalStrategyError
from syncctl.incremental.planner import IncrementalPlanner


class FakeWatermarkReader:
    def __init__(self, snapshot: WatermarkSnapshot) -> None:
        self.snapshot = snapshot
        self.received_start = None

    def capture(self, job, start_position):
        self.received_start = start_position
        return self.snapshot


class IncrementalPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.run_id = UUID("00000000-0000-0000-0000-000000000001")
        self.start = CompositeWatermarkPosition(
            datetime(2026, 8, 29, tzinfo=timezone.utc), "10"
        )
        self.end = CompositeWatermarkPosition(
            datetime(2026, 8, 30, tzinfo=timezone.utc), "20"
        )

    def test_composite_plan_has_fixed_high_watermark_and_stable_order(self) -> None:
        reader = FakeWatermarkReader(WatermarkSnapshot(self.end, True))
        job = build_demo_job()
        checkpoint = Checkpoint(job.job_id, self.start, self.start, "v1", self.start.updated_at)

        plan = IncrementalPlanner(reader).plan(job, self.run_id, checkpoint)

        self.assertEqual(self.start, plan.start_position)
        self.assertEqual(self.end, plan.high_watermark)
        self.assertTrue(plan.has_work)
        self.assertEqual(("updated_at", "id"), plan.ordering_fields)
        self.assertEqual(self.start, reader.received_start)

    def test_empty_increment_has_no_work_and_does_not_invent_a_watermark(self) -> None:
        reader = FakeWatermarkReader(WatermarkSnapshot(None, False))

        plan = IncrementalPlanner(reader).plan(build_demo_job(), self.run_id, None)

        self.assertFalse(plan.has_work)
        self.assertIsNone(plan.high_watermark)

    def test_primary_key_mode_uses_primary_key_order(self) -> None:
        job = build_demo_job()
        from dataclasses import replace

        job = replace(
            job,
            incremental=replace(
                job.incremental,
                mode=IncrementalMode.PRIMARY_KEY,
                updated_at_field=None,
            ),
        )
        reader = FakeWatermarkReader(WatermarkSnapshot(PrimaryKeyPosition("99"), True))

        plan = IncrementalPlanner(reader).plan(job, self.run_id, None)

        self.assertEqual(("id",), plan.ordering_fields)

    def test_configuration_version_change_blocks_unsafe_resume(self) -> None:
        reader = FakeWatermarkReader(WatermarkSnapshot(self.end, True))
        job = build_demo_job()
        checkpoint = Checkpoint(job.job_id, self.start, self.start, "old-version", self.start.updated_at)

        with self.assertRaisesRegex(IncrementalStrategyError, "configuration version"):
            IncrementalPlanner(reader).plan(job, self.run_id, checkpoint)

    def test_wrong_watermark_type_is_rejected(self) -> None:
        reader = FakeWatermarkReader(WatermarkSnapshot(PrimaryKeyPosition("20"), True))

        with self.assertRaisesRegex(IncrementalStrategyError, "source high watermark"):
            IncrementalPlanner(reader).plan(build_demo_job(), self.run_id, None)
