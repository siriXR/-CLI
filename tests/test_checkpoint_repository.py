from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from syncctl.checkpoint.errors import CheckpointRepositoryError
from syncctl.checkpoint.sqlite import SqliteCheckpointRepository
from syncctl.demo import build_demo_job
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    CheckpointResetRequest,
    CompositeWatermarkPosition,
    PrimaryKeyPosition,
    SyncPlan,
    WriteResult,
)


class SqliteCheckpointRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self._temporary_directory.name) / "syncctl-state.sqlite3"
        self.repository = SqliteCheckpointRepository(self.database_path)
        self.job = build_demo_job()
        self.run_id = UUID("00000000-0000-0000-0000-000000000011")
        self.first = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "1")
        self.second = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "2")
        self.plan = SyncPlan(self.run_id, self.job.job_id, None, self.second, 1, True, ("updated_at", "id"))

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def test_commit_survives_repository_recreation(self) -> None:
        committed = self.repository.commit(self.job, self.plan, self._result(self.first))

        reopened = SqliteCheckpointRepository(self.database_path)

        self.assertEqual(committed, reopened.get_latest(self.job.job_id))

    def test_commit_advances_only_after_valid_write_and_does_not_move_backward(self) -> None:
        self.repository.commit(self.job, self.plan, self._result(self.second))

        returned = self.repository.commit(self.job, self.plan, self._result(self.first))

        self.assertEqual(self.second, returned.position)
        self.assertEqual(self.second, self.repository.get_latest(self.job.job_id).position)

    def test_rejects_write_result_outside_fixed_plan_boundary(self) -> None:
        beyond_end = CompositeWatermarkPosition(datetime(2026, 8, 31, tzinfo=timezone.utc), "1")

        with self.assertRaisesRegex(CheckpointRepositoryError, "high watermark"):
            self.repository.commit(self.job, self.plan, self._result(beyond_end))

        self.assertIsNone(self.repository.get_latest(self.job.job_id))

    def test_reset_replaces_position_and_creates_auditable_event(self) -> None:
        self.repository.commit(self.job, self.plan, self._result(self.first))
        reset_time = datetime(2026, 8, 31, tzinfo=timezone.utc)
        request = CheckpointResetRequest(
            job_id=self.job.job_id,
            new_position=self.second,
            configuration_version="v2",
            requested_by="interviewer@example.com",
            requested_at=reset_time,
        )

        checkpoint = self.repository.reset(request)
        events = self.repository.list_audit_events(self.job.job_id)

        self.assertEqual("v2", checkpoint.configuration_version)
        self.assertEqual(self.second, checkpoint.position)
        self.assertEqual(["commit", "reset"], [event.action for event in events])
        self.assertEqual(self.first, events[-1].old_position)
        self.assertEqual("interviewer@example.com", events[-1].actor)

    def test_configuration_change_requires_explicit_reset(self) -> None:
        self.repository.commit(self.job, self.plan, self._result(self.first))
        changed_job = replace(self.job, configuration_version="v2")

        with self.assertRaisesRegex(CheckpointRepositoryError, "reset explicitly"):
            self.repository.commit(changed_job, self.plan, self._result(self.second))

    def test_primary_key_mode_round_trips_through_storage(self) -> None:
        job = replace(
            self.job,
            incremental=replace(
                self.job.incremental,
                mode=IncrementalMode.PRIMARY_KEY,
                updated_at_field=None,
            ),
        )
        position = PrimaryKeyPosition("42")
        plan = SyncPlan(self.run_id, job.job_id, None, position, 1, True, ("id",))

        self.repository.commit(job, plan, WriteResult(self.run_id, "shard-0", 1, position))

        self.assertEqual(position, self.repository.get_latest(job.job_id).position)

    def _result(self, position: CompositeWatermarkPosition) -> WriteResult:
        return WriteResult(self.run_id, "shard-0", 1, position)
