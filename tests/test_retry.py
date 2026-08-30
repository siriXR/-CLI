from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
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
from syncctl.domain.models import CompositeWatermarkPosition, RecordBatch, RecordEnvelope, WriteResult
from syncctl.observability.events import InMemoryEventLogger
from syncctl.retry.executor import RetryExecutor
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.mapper import MappingBatchTransformer
from syncctl.transform.reporter import InMemoryBatchErrorReporter


class FlakyWriter:
    def __init__(self, failures_before_success: int) -> None:
        self._failures_remaining = failures_before_success
        self.calls = 0

    def write_batch(self, job, batch):
        self.calls += 1
        if self._failures_remaining:
            self._failures_remaining -= 1
            raise TimeoutError("target connection timed out")
        return WriteResult(batch.run_id, batch.shard_id, len(batch.records), batch.records[-1].source_position)


class RetryExecutorTests(unittest.TestCase):
    def test_retries_transient_failures_with_exponential_backoff(self) -> None:
        delays: list[float] = []
        attempts = 0

        def operation() -> str:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ConnectionError("temporary network failure")
            return "written"

        outcome = RetryExecutor(3, base_delay_seconds=0.25, sleeper=delays.append).execute(operation)

        self.assertEqual("written", outcome.value)
        self.assertEqual(2, outcome.retry_count)
        self.assertEqual([0.25, 0.5], delays)

    def test_does_not_retry_non_transient_errors(self) -> None:
        attempts = 0

        def operation() -> None:
            nonlocal attempts
            attempts += 1
            raise ValueError("invalid target column")

        with self.assertRaises(ValueError):
            RetryExecutor(3, sleeper=lambda _: None).execute(operation)
        self.assertEqual(1, attempts)

    def test_engine_exposes_retries_after_a_transient_target_timeout(self) -> None:
        job = build_demo_job()
        job = replace(
            job,
            execution=replace(job.execution, max_retry_attempts=1),
        )
        position = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "1")
        batch = RecordBatch(
            UUID("00000000-0000-0000-0000-000000000031"),
            "shard-0",
            [RecordEnvelope(position, "1", {"id": "1", "amount": 5})],
        )
        writer = FlakyWriter(failures_before_success=1)
        events = InMemoryEventLogger()
        engine = SyncEngine(
            validator=DemoValidator(),
            planner=DemoPlanner(position),
            source_connector=DemoSourceConnector(DemoReader([batch])),
            target_connector=DemoTargetConnector(writer),
            checkpoint_repository=DemoCheckpointRepository(),
            run_repository=DemoRunRepository(),
            job_lock=DemoJobLock(),
            transformer=MappingBatchTransformer(BuiltinConversionCatalog()),
            error_reporter=InMemoryBatchErrorReporter(),
            event_logger=events,
        )

        run = engine.synchronize(job)

        self.assertEqual(RunStatus.SUCCEEDED, run.status)
        self.assertEqual(2, writer.calls)
        self.assertEqual(1, run.retry_count)
        self.assertIn("write_retried", [event.event_type for event in events.events])
