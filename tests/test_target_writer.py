from __future__ import annotations

import unittest
from datetime import datetime, timezone
from uuid import UUID

from syncctl.demo import build_demo_job
from syncctl.domain.models import CompositeWatermarkPosition, RecordBatch, RecordEnvelope
from syncctl.target.errors import TargetWriteError
from syncctl.target.in_memory import InMemoryTargetConnector, InMemoryTargetStore, InMemoryTargetWriter


class InMemoryTargetWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job = build_demo_job()
        self.store = InMemoryTargetStore()
        self.writer = InMemoryTargetWriter(self.store)
        self.run_id = UUID("00000000-0000-0000-0000-000000000001")
        self.time = datetime(2026, 8, 30, tzinfo=timezone.utc)

    def batch(self, records: list[tuple[str, dict[str, object]]]) -> RecordBatch:
        return RecordBatch(
            self.run_id,
            "shard-0",
            [
                RecordEnvelope(
                    CompositeWatermarkPosition(self.time, primary_key),
                    primary_key,
                    payload,
                )
                for primary_key, payload in records
            ],
        )

    def test_upsert_replays_same_key_without_creating_a_duplicate(self) -> None:
        self.writer.write_batch(self.job, self.batch([("1", {"id": "1", "amount": 10})]))
        result = self.writer.write_batch(
            self.job,
            self.batch([("1", {"id": "1", "amount": 20})]),
        )

        rows = self.store.snapshot(self.job.target_table)
        self.assertEqual(1, len(rows))
        self.assertEqual(20, rows["1"]["amount"])
        self.assertEqual("1", result.highest_committed_position.primary_key_value)

    def test_invalid_batch_does_not_partially_commit_valid_rows(self) -> None:
        batch = self.batch(
            [
                ("1", {"id": "1", "amount": 10}),
                ("2", {"amount": 20}),
            ]
        )
        with self.assertRaises(TargetWriteError):
            self.writer.write_batch(self.job, batch)

        self.assertEqual({}, self.store.snapshot(self.job.target_table))

    def test_connector_returns_a_target_writer(self) -> None:
        connector = InMemoryTargetConnector(self.store)
        self.assertIsInstance(connector.open_writer(self.job), InMemoryTargetWriter)
