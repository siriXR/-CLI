from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from syncctl.application.engine import SyncEngine
from syncctl.demo import (
    DemoCheckpointRepository,
    DemoJobLock,
    DemoPlanner,
    DemoReader,
    DemoRunRepository,
    DemoSourceConnector,
    DemoTargetConnector,
    DemoValidator,
    build_demo_job,
)
from syncctl.domain.enums import RunStatus
from syncctl.domain.models import RecordBatch, RecordEnvelope, Run
from syncctl.observability.events import InMemoryEventLogger, JsonLineEventLogger
from syncctl.observability.runs import SqliteRunRepository
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.mapper import MappingBatchTransformer
from syncctl.transform.reporter import InMemoryBatchErrorReporter


class FailingWriter:
    def write_batch(self, job, batch):
        raise RuntimeError("database password=super-secret-value timed out")


class ObservabilityTests(unittest.TestCase):
    def test_failed_run_records_a_safe_summary_and_structured_event(self) -> None:
        job = build_demo_job()
        from syncctl.domain.models import CompositeWatermarkPosition

        watermark = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "1")
        batch = RecordBatch(
            UUID("00000000-0000-0000-0000-000000000021"),
            "shard-0",
            [RecordEnvelope(watermark, "1", {"id": "1", "amount": 5})],
        )
        events = InMemoryEventLogger()
        engine = SyncEngine(
            validator=DemoValidator(),
            planner=DemoPlanner(watermark),
            source_connector=DemoSourceConnector(DemoReader([batch])),
            target_connector=DemoTargetConnector(FailingWriter()),
            checkpoint_repository=DemoCheckpointRepository(),
            run_repository=DemoRunRepository(),
            job_lock=DemoJobLock(),
            transformer=MappingBatchTransformer(BuiltinConversionCatalog()),
            error_reporter=InMemoryBatchErrorReporter(),
            event_logger=events,
        )

        run = engine.synchronize(job)

        self.assertEqual(RunStatus.FAILED, run.status)
        self.assertNotIn("super-secret-value", run.error_summary or "")
        self.assertIn("[REDACTED]", run.error_summary or "")
        self.assertEqual("run_finished", events.events[-1].event_type)
        self.assertEqual("failed", events.events[-1].attributes["status"])

    def test_json_logger_writes_one_json_object_per_event(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            logger = JsonLineEventLogger(path)
            from syncctl.domain.models import RunEvent

            logger.emit(
                RunEvent(
                    UUID("00000000-0000-0000-0000-000000000022"),
                    "orders",
                    "run_finished",
                    datetime(2026, 8, 30, tzinfo=timezone.utc),
                    {"status": "succeeded", "records_written": 2},
                )
            )

            event = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual("orders", event["job_id"])
            self.assertEqual(2, event["attributes"]["records_written"])

    def test_run_repository_survives_recreation_with_failure_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.sqlite3"
            run = Run(
                UUID("00000000-0000-0000-0000-000000000023"),
                "orders",
                RunStatus.FAILED,
                datetime(2026, 8, 30, tzinfo=timezone.utc),
                datetime(2026, 8, 30, 0, 1, tzinfo=timezone.utc),
                10,
                8,
                2,
                1,
                "TargetWriteError: timed out",
            )
            repository = SqliteRunRepository(path)
            repository.create(run)

            restored = SqliteRunRepository(path).get(run.run_id)

            self.assertEqual(run, restored)
