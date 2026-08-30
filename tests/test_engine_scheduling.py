from __future__ import annotations

import threading
import unittest
from dataclasses import replace
from datetime import datetime, timezone

from syncctl.application.engine import SyncEngine
from syncctl.demo import DemoCheckpointRepository, DemoJobLock, DemoRunRepository, build_demo_job
from syncctl.domain.enums import RunStatus
from syncctl.domain.models import (
    CompositeWatermarkPosition,
    RecordBatch,
    RecordEnvelope,
    SyncPlan,
    ValidationReport,
    WriteResult,
)
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.mapper import MappingBatchTransformer
from syncctl.transform.reporter import InMemoryBatchErrorReporter


class AlwaysValid:
    def validate(self, job):
        return ValidationReport(job.job_id, [])


class TwoBatchPlanner:
    def __init__(self, end_position):
        self.end_position = end_position

    def plan(self, job, run_id, checkpoint):
        return SyncPlan(run_id, job.job_id, None, self.end_position, 1, True, ("updated_at", "id"))


class StaticReader:
    def __init__(self, positions):
        self.positions = positions

    def read_batches(self, job, plan):
        for position in self.positions:
            yield RecordBatch(
                plan.run_id,
                "shard-0",
                [RecordEnvelope(position, position.primary_key_value, {"id": position.primary_key_value, "amount": 1})],
            )


class StaticSourceConnector:
    def __init__(self, reader):
        self.reader = reader

    def open_reader(self, job):
        return self.reader


class OutOfOrderWriter:
    def __init__(self) -> None:
        self.second_finished = threading.Event()
        self.completed: list[str] = []
        self._lock = threading.Lock()

    def write_batch(self, job, batch):
        primary_key = batch.records[0].source_primary_key
        if primary_key == "1":
            self.second_finished.wait(timeout=2)
        else:
            self.second_finished.set()
        with self._lock:
            self.completed.append(primary_key)
        return WriteResult(batch.run_id, batch.shard_id, 1, batch.records[0].source_position)


class StaticTargetConnector:
    def __init__(self, writer):
        self.writer = writer

    def open_writer(self, job):
        return self.writer


class RecordingCheckpointRepository(DemoCheckpointRepository):
    def __init__(self) -> None:
        super().__init__()
        self.committed_positions: list[str] = []

    def commit(self, job, plan, result):
        self.committed_positions.append(result.highest_committed_position.primary_key_value)
        return super().commit(job, plan, result)


class EngineSchedulingTests(unittest.TestCase):
    def test_checkpoint_commits_in_source_order_when_writes_finish_out_of_order(self) -> None:
        first = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "1")
        second = CompositeWatermarkPosition(datetime(2026, 8, 30, tzinfo=timezone.utc), "2")
        job = replace(
            build_demo_job(),
            execution=replace(build_demo_job().execution, max_concurrency=2, queue_capacity=1),
        )
        writer = OutOfOrderWriter()
        checkpoints = RecordingCheckpointRepository()
        engine = SyncEngine(
            validator=AlwaysValid(),
            planner=TwoBatchPlanner(second),
            source_connector=StaticSourceConnector(StaticReader([first, second])),
            target_connector=StaticTargetConnector(writer),
            checkpoint_repository=checkpoints,
            run_repository=DemoRunRepository(),
            job_lock=DemoJobLock(),
            transformer=MappingBatchTransformer(BuiltinConversionCatalog()),
            error_reporter=InMemoryBatchErrorReporter(),
        )

        run = engine.synchronize(job)

        self.assertEqual(RunStatus.SUCCEEDED, run.status)
        self.assertEqual(["2", "1"], writer.completed)
        self.assertEqual(["1", "2"], checkpoints.committed_positions)
