from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from syncctl.domain.enums import RunStatus
from syncctl.domain.models import Run
from syncctl.main import main
from syncctl.observability.runs import SqliteRunRepository


class RuntimeEntryPointTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.configuration_path = self.root / "jobs.json"
        self.state_directory = self.root / "state"
        self.configuration_path.write_text(json.dumps(self._document()), encoding="utf-8")

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def test_validate_bootstraps_all_dependencies_and_blocks_uninstalled_driver(self) -> None:
        output = io.StringIO()
        with patch.dict(os.environ, {"SOURCE_URL": "safe", "TARGET_URL": "safe"}, clear=False):
            with redirect_stdout(output):
                exit_code = main(
                    [
                        "--config", str(self.configuration_path),
                        "--state-dir", str(self.state_directory),
                        "validate", "--job", "orders",
                    ]
                )

        self.assertEqual(1, exit_code)
        self.assertIn("DRIVER_NOT_AVAILABLE", output.getvalue())
        self.assertTrue((self.state_directory / "checkpoints.sqlite3").is_file())
        self.assertTrue((self.state_directory / "runs.sqlite3").is_file())

    def test_status_reads_a_run_persisted_by_an_earlier_process(self) -> None:
        run = Run(
            UUID("00000000-0000-0000-0000-000000000041"),
            "orders",
            RunStatus.SUCCEEDED,
            datetime(2026, 8, 30, tzinfo=timezone.utc),
            datetime(2026, 8, 30, 0, 1, tzinfo=timezone.utc),
            2,
            2,
            0,
            0,
        )
        self.state_directory.mkdir()
        SqliteRunRepository(self.state_directory / "runs.sqlite3").create(run)
        output = io.StringIO()

        with redirect_stdout(output):
            exit_code = main(
                [
                    "--config", str(self.configuration_path),
                    "--state-dir", str(self.state_directory),
                    "status", "--run", str(run.run_id),
                ]
            )

        self.assertEqual(0, exit_code)
        self.assertIn('"status": "succeeded"', output.getvalue())

    def _document(self) -> dict[str, object]:
        return {
            "connections": {
                "source": {"driver": "postgresql", "secret_reference": "env:SOURCE_URL"},
                "target": {"driver": "postgresql", "secret_reference": "env:TARGET_URL"},
            },
            "jobs": [
                {
                    "job_id": "orders",
                    "description": "test configuration",
                    "source": "source",
                    "target": "target",
                    "source_table": "orders",
                    "target_table": "orders_copy",
                    "target_unique_key": "id",
                    "incremental": {
                        "mode": "primary_key",
                        "primary_key_field": "id",
                    },
                    "field_mappings": [{"source_field": "id", "target_field": "id"}],
                    "execution": {
                        "batch_size": 10,
                        "max_concurrency": 1,
                        "queue_capacity": 1,
                        "timeout_seconds": 30,
                        "max_retry_attempts": 1,
                    },
                    "error_policy": "fail_run",
                    "configuration_version": "v1",
                }
            ],
        }
