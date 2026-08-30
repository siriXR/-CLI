from __future__ import annotations

import threading
import unittest
from time import sleep
from uuid import UUID

from syncctl.domain.models import PrimaryKeyPosition, WriteResult
from syncctl.scheduling.bounded import BoundedWriteScheduler


def result(sequence: int) -> WriteResult:
    return WriteResult(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        shard_id="shard-0",
        records_written=1,
        highest_committed_position=PrimaryKeyPosition(str(sequence)),
    )


class BoundedWriteSchedulerTests(unittest.TestCase):
    def test_submit_blocks_when_running_and_queued_capacity_is_full(self) -> None:
        release_first = threading.Event()
        third_returned = threading.Event()

        def first_operation() -> WriteResult:
            release_first.wait(timeout=2)
            return result(1)

        with BoundedWriteScheduler(max_workers=1, max_queued_batches=1) as scheduler:
            first = scheduler.submit(first_operation)
            second = scheduler.submit(lambda: result(2))

            def submit_third() -> None:
                scheduler.submit(lambda: result(3))
                third_returned.set()

            producer = threading.Thread(target=submit_third)
            producer.start()
            sleep(0.05)
            self.assertFalse(third_returned.is_set())

            release_first.set()
            self.assertEqual(1, first.future.result(timeout=1).records_written)
            self.assertEqual(1, second.future.result(timeout=1).records_written)
            producer.join(timeout=1)
            self.assertTrue(third_returned.is_set())

    def test_sequence_numbers_follow_submission_order(self) -> None:
        with BoundedWriteScheduler(max_workers=2, max_queued_batches=0) as scheduler:
            first = scheduler.submit(lambda: result(1))
            second = scheduler.submit(lambda: result(2))
            self.assertEqual((0, 1), (first.sequence_number, second.sequence_number))
