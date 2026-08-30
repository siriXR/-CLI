from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from uuid import UUID

from syncctl.cli import (
    EXIT_EXECUTION_FAILURE,
    EXIT_NOT_FOUND,
    EXIT_SUCCESS,
    SyncCtlCli,
)
from syncctl.domain.enums import RunStatus, Severity
from syncctl.domain.models import (
    Checkpoint,
    CompositeWatermarkPosition,
    Issue,
    Run,
    SyncPlan,
    ValidationReport,
)


class FakeCliService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.position = CompositeWatermarkPosition(
            datetime(2026, 8, 30, tzinfo=timezone.utc), "2"
        )
        self.run = Run(
            UUID("00000000-0000-0000-0000-000000000001"),
            "orders",
            RunStatus.SUCCEEDED,
            datetime(2026, 8, 30, tzinfo=timezone.utc),
            datetime(2026, 8, 30, tzinfo=timezone.utc),
            2,
            2,
            0,
            0,
        )

    def validate_job(self, job_name: str) -> ValidationReport:
        self.calls.append(("validate", job_name))
        issues = [] if job_name == "orders" else [Issue("BAD_JOB", "invalid", Severity.ERROR)]
        return ValidationReport(job_name, issues)

    def plan_job(self, job_name: str) -> SyncPlan:
        self.calls.append(("plan", job_name))
        return SyncPlan(self.run.run_id, job_name, None, self.position, 1)

    def synchronize_job(self, job_name: str) -> Run:
        self.calls.append(("sync", job_name))
        return self.run

    def get_run(self, run_id: UUID) -> Run | None:
        self.calls.append(("status", str(run_id)))
        return self.run if run_id == self.run.run_id else None

    def get_checkpoint(self, job_name: str) -> Checkpoint | None:
        self.calls.append(("checkpoint_show", job_name))
        return Checkpoint(job_name, self.position, self.position, "v1", self.run.started_at)

    def reset_checkpoint(self, job_name: str, position_text: str) -> Checkpoint:
        self.calls.append(("checkpoint_reset", f"{job_name}:{position_text}"))
        return Checkpoint(job_name, self.position, self.position, "v1", self.run.started_at)


class SyncCtlCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = FakeCliService()
        self.cli = SyncCtlCli(self.service)

    def run_cli(self, args: list[str]) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = self.cli.run(args)
        return exit_code, output.getvalue()

    def test_sync_dispatches_and_reports_success(self) -> None:
        exit_code, output = self.run_cli(["sync", "--job", "orders"])
        self.assertEqual(EXIT_SUCCESS, exit_code)
        self.assertEqual([("sync", "orders")], self.service.calls)
        self.assertIn('"status": "succeeded"', output)

    def test_validate_returns_failure_for_error_report(self) -> None:
        exit_code, _ = self.run_cli(["validate", "--job", "broken"])
        self.assertEqual(EXIT_EXECUTION_FAILURE, exit_code)

    def test_checkpoint_reset_requires_confirmation_flag(self) -> None:
        with self.assertRaises(SystemExit):
            self.cli.run(["checkpoint", "reset", "--job", "orders", "--to", "2"])

    def test_status_returns_not_found_exit_code(self) -> None:
        unknown = "00000000-0000-0000-0000-000000000099"
        exit_code, output = self.run_cli(["status", "--run", unknown])
        self.assertEqual(EXIT_NOT_FOUND, exit_code)
        self.assertIn("not found", output)
