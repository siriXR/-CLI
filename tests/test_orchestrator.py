from __future__ import annotations

import unittest
from datetime import datetime, timezone
from uuid import UUID

from syncctl.application.errors import JobNotFoundError, PreflightBlockedError
from syncctl.application.orchestrator import TaskOrchestrator
from syncctl.demo import DemoCheckpointRepository, DemoRunRepository, build_demo_job
from syncctl.domain.enums import RunStatus, Severity
from syncctl.domain.models import (
    CompositeWatermarkPosition,
    Issue,
    Run,
    SyncPlan,
    ValidationReport,
)


class FakeCatalog:
    def __init__(self) -> None:
        self.job = build_demo_job()

    def get_job(self, job_id: str):
        return self.job if job_id == self.job.job_id else None


class FakeValidator:
    def __init__(self, issues: list[Issue] | None = None) -> None:
        self.issues = issues or []

    def validate(self, job):
        return ValidationReport(job.job_id, self.issues)


class FakePlanner:
    def __init__(self) -> None:
        self.called = False
        self.position = CompositeWatermarkPosition(
            datetime(2026, 8, 30, tzinfo=timezone.utc), "2"
        )

    def plan(self, job, run_id, checkpoint):
        self.called = True
        return SyncPlan(run_id, job.job_id, None if checkpoint is None else checkpoint.position, self.position, 1)


class FakeEngine:
    def __init__(self) -> None:
        self.called_with = None

    def synchronize(self, job):
        self.called_with = job
        return Run(
            UUID("00000000-0000-0000-0000-000000000001"),
            job.job_id,
            RunStatus.SUCCEEDED,
            datetime(2026, 8, 30, tzinfo=timezone.utc),
            datetime(2026, 8, 30, tzinfo=timezone.utc),
            0,
            0,
            0,
            0,
        )


class FakeIdentity:
    def current_operator(self) -> str:
        return "test-operator"


class TaskOrchestratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = FakeCatalog()
        self.validator = FakeValidator()
        self.planner = FakePlanner()
        self.engine = FakeEngine()
        self.checkpoints = DemoCheckpointRepository()
        self.runs = DemoRunRepository()
        self.orchestrator = TaskOrchestrator(
            self.catalog,
            self.validator,
            self.planner,
            self.engine,
            self.checkpoints,
            self.runs,
            FakeIdentity(),
        )

    def test_plan_validates_before_creating_a_preview(self) -> None:
        preview = self.orchestrator.plan_job("orders-demo")
        self.assertTrue(self.planner.called)
        self.assertEqual("orders-demo", preview.plan.job_id)
        self.assertEqual([], preview.warnings)

    def test_plan_is_blocked_by_preflight_error(self) -> None:
        self.validator.issues = [Issue("TABLE_NOT_FOUND", "source missing", Severity.ERROR)]
        with self.assertRaises(PreflightBlockedError):
            self.orchestrator.plan_job("orders-demo")
        self.assertFalse(self.planner.called)

    def test_sync_resolves_job_then_delegates_to_engine(self) -> None:
        run = self.orchestrator.synchronize_job("orders-demo")
        self.assertEqual(RunStatus.SUCCEEDED, run.status)
        self.assertEqual("orders-demo", self.engine.called_with.job_id)

    def test_reset_parses_a_composite_position(self) -> None:
        checkpoint = self.orchestrator.reset_checkpoint(
            "orders-demo", "2026-08-30T08:00:00+00:00|42"
        )
        self.assertEqual("42", checkpoint.position.primary_key_value)
        self.assertEqual(checkpoint.position, checkpoint.high_watermark)

    def test_unknown_job_is_rejected(self) -> None:
        with self.assertRaises(JobNotFoundError):
            self.orchestrator.validate_job("unknown")
