from __future__ import annotations

from collections import deque
from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

from syncctl.contracts.sync import (
    CheckpointRepository,
    JobLock,
    JobValidator,
    RunRepository,
    SourceConnector,
    SyncOrchestrator,
    SyncPlanner,
    TargetConnector,
)
from syncctl.contracts.observability import EventLogger
from syncctl.contracts.transform import BatchErrorReporter, RecordBatchTransformer
from syncctl.domain.enums import RunStatus, Severity
from syncctl.domain.models import JobSpec, Run, RunEvent, SyncPlan, WriteResult
from syncctl.observability.safety import safe_error_summary
from syncctl.retry.executor import RetryExecutor, RetryOutcome
from syncctl.scheduling.bounded import BoundedWriteScheduler, ScheduledWrite
from syncctl.transform.errors import BatchTransformationError


class SyncEngine(SyncOrchestrator):
    """Coordinates one job through validation, planning, transfer, and recovery state."""

    def __init__(
        self,
        validator: JobValidator,
        planner: SyncPlanner,
        source_connector: SourceConnector,
        target_connector: TargetConnector,
        checkpoint_repository: CheckpointRepository,
        run_repository: RunRepository,
        job_lock: JobLock,
        transformer: RecordBatchTransformer,
        error_reporter: BatchErrorReporter,
        event_logger: EventLogger | None = None,
    ) -> None:
        self._validator = validator
        self._planner = planner
        self._source_connector = source_connector
        self._target_connector = target_connector
        self._checkpoint_repository = checkpoint_repository
        self._run_repository = run_repository
        self._job_lock = job_lock
        self._transformer = transformer
        self._error_reporter = error_reporter
        self._event_logger = event_logger

    def synchronize(self, job: JobSpec) -> Run:
        run = self._create_run(job.job_id)
        self._run_repository.create(run)
        self._emit(run, "run_created")
        lock_acquired = False

        try:
            run = replace(run, status=RunStatus.VALIDATING)
            self._update_run(run)
            report = self._validator.validate(job)
            if any(issue.severity is Severity.ERROR for issue in report.issues):
                return self._finish(run, RunStatus.FAILED, "preflight validation failed")

            self._job_lock.acquire(job.job_id, run.run_id)
            lock_acquired = True

            checkpoint = self._checkpoint_repository.get_latest(job.job_id)
            plan = self._planner.plan(job, run.run_id, checkpoint)
            run = replace(run, status=RunStatus.RUNNING)
            self._update_run(run)

            if plan.has_work:
                reader = self._source_connector.open_reader(job)
                writer = self._target_connector.open_writer(job)
                pending_writes: deque[ScheduledWrite] = deque()
                with BoundedWriteScheduler(
                    max_workers=job.execution.max_concurrency,
                    max_queued_batches=job.execution.queue_capacity,
                ) as scheduler:
                    for batch in reader.read_batches(job, plan):
                        run = replace(
                            run,
                            records_read=run.records_read + len(batch.records),
                        )
                        transformation = self._transformer.transform(job, batch)
                        if transformation.issues:
                            self._error_reporter.report(job, batch, list(transformation.issues))
                        run = replace(
                            run,
                            records_failed=run.records_failed + transformation.rejected_record_count,
                        )
                        if transformation.accepted_batch.records:
                            accepted_batch = transformation.accepted_batch
                            pending_writes.append(
                                scheduler.submit(
                                    lambda batch_to_write=accepted_batch: self._write_with_retry(
                                        writer, job, batch_to_write
                                    )
                                )
                            )
                        if len(pending_writes) >= scheduler.capacity:
                            run = self._commit_next(job, plan, pending_writes, run)
                        self._update_run(run, "batch_progress")
                    while pending_writes:
                        run = self._commit_next(job, plan, pending_writes, run)
                        self._update_run(run, "batch_progress")

            return self._finish(run, RunStatus.SUCCEEDED)
        except BatchTransformationError as error:
            self._error_reporter.report(job, error.batch, error.issues)
            run = replace(run, records_failed=run.records_failed + error.rejected_record_count)
            return self._finish(run, RunStatus.FAILED, safe_error_summary(error))
        except Exception as error:
            return self._finish(run, RunStatus.FAILED, safe_error_summary(error))
        finally:
            if lock_acquired:
                self._job_lock.release(job.job_id, run.run_id)

    def _create_run(self, job_id: str) -> Run:
        return Run(
            run_id=uuid4(),
            job_id=job_id,
            status=RunStatus.PENDING,
            started_at=datetime.now(timezone.utc),
            completed_at=None,
            records_read=0,
            records_written=0,
            records_failed=0,
            retry_count=0,
        )

    def _finish(self, run: Run, status: RunStatus, error_summary: str | None = None) -> Run:
        completed_run = replace(
            run,
            status=status,
            completed_at=datetime.now(timezone.utc),
            error_summary=error_summary,
        )
        self._update_run(completed_run, "run_finished")
        return completed_run

    def _update_run(self, run: Run, event_type: str = "run_progress") -> None:
        self._run_repository.update(run)
        self._emit(run, event_type)

    def _emit(self, run: Run, event_type: str) -> None:
        if self._event_logger is None:
            return
        self._event_logger.emit(
            RunEvent(
                run_id=run.run_id,
                job_id=run.job_id,
                event_type=event_type,
                occurred_at=datetime.now(timezone.utc),
                attributes={
                    "status": run.status.value,
                    "records_read": run.records_read,
                    "records_written": run.records_written,
                    "records_failed": run.records_failed,
                    "retry_count": run.retry_count,
                    "error_summary": run.error_summary,
                },
            )
        )

    def _commit_next(
        self,
        job: JobSpec,
        plan: SyncPlan,
        pending_writes: deque[ScheduledWrite],
        run: Run,
    ) -> Run:
        scheduled = pending_writes.popleft()
        outcome: RetryOutcome[WriteResult] = scheduled.future.result()
        result = outcome.value
        self._checkpoint_repository.commit(job, plan, result)
        updated_run = replace(
            run,
            records_written=run.records_written + result.records_written,
            retry_count=run.retry_count + outcome.retry_count,
        )
        if outcome.retry_count:
            self._emit(updated_run, "write_retried")
        return updated_run

    def _write_with_retry(self, writer, job: JobSpec, batch) -> RetryOutcome[WriteResult]:
        """Runs in a bounded worker; retry delay therefore also participates in backpressure."""
        executor = RetryExecutor(job.execution.max_retry_attempts)
        return executor.execute(lambda: writer.write_batch(job, batch))
