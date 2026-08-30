from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from syncctl.main import main


class MemoryDemoCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.config = self.root / "jobs.json"
        self.fixture = self.root / "data.json"
        self.state = self.root / "state"
        self.config.write_text(json.dumps(self._config_document()), encoding="utf-8")
        self.fixture.write_text(json.dumps(self._fixture_document()), encoding="utf-8")

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def test_complete_cli_flow_uses_fixture_and_persists_checkpoint(self) -> None:
        with patch.dict(os.environ, {"SYNCCTL_MEMORY_SOURCE": "local", "SYNCCTL_MEMORY_TARGET": "local"}, clear=False):
            validate_code, validate_output = self._run("validate", "--job", "orders")
            plan_code, plan_output = self._run("plan", "--job", "orders")
            sync_code, sync_output = self._run("sync", "--job", "orders")
            checkpoint_code, checkpoint_output = self._run("checkpoint", "show", "--job", "orders")

        self.assertEqual(0, validate_code)
        self.assertIn('"issues": []', validate_output)
        self.assertEqual(0, plan_code)
        self.assertIn('"has_work": true', plan_output)
        self.assertEqual(0, sync_code)
        self.assertIn('"records_written": 3', sync_output)
        self.assertEqual(0, checkpoint_code)
        self.assertIn('"primary_key_value": "3"', checkpoint_output)

    def _run(self, *command: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main([
                "--config", str(self.config),
                "--memory-data", str(self.fixture),
                "--state-dir", str(self.state),
                *command,
            ])
        return code, output.getvalue()

    def _config_document(self) -> dict[str, object]:
        return {
            "connections": {
                "source": {"driver": "memory", "secret_reference": "env:SYNCCTL_MEMORY_SOURCE"},
                "target": {"driver": "memory", "secret_reference": "env:SYNCCTL_MEMORY_TARGET"},
            },
            "jobs": [{
                "job_id": "orders", "description": "memory demo", "source": "source", "target": "target",
                "source_table": "orders", "target_table": "analytics_orders", "target_unique_key": "id",
                "incremental": {"mode": "composite_watermark", "primary_key_field": "id", "updated_at_field": "updated_at"},
                "field_mappings": [
                    {"source_field": "id", "target_field": "id", "required": True},
                    {"source_field": "updated_at", "target_field": "updated_at", "required": True},
                ],
                "execution": {"batch_size": 2, "max_concurrency": 1, "queue_capacity": 1, "timeout_seconds": 30, "max_retry_attempts": 0},
                "error_policy": "fail_run", "configuration_version": "v1",
            }],
        }

    def _fixture_document(self) -> dict[str, object]:
        columns = {
            "id": {"data_type": "string", "nullable": False},
            "updated_at": {"data_type": "string", "nullable": False},
        }
        return {
            "source_tables": {"orders": [
                {"id": "1", "updated_at": "2026-08-30T09:00:00+00:00"},
                {"id": "2", "updated_at": "2026-08-30T09:05:00+00:00"},
                {"id": "3", "updated_at": "2026-08-30T09:10:00+00:00"},
            ]},
            "source_schemas": {"orders": {"columns": columns}},
            "target_schemas": {"analytics_orders": {"columns": columns}},
        }
