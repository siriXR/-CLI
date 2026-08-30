from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator
from uuid import UUID

from syncctl.contracts.sync import RunRepository
from syncctl.domain.enums import RunStatus
from syncctl.domain.models import Run


class SqliteRunRepository(RunRepository):
    """Persists run lifecycle and counters so status remains available after process restart."""

    def __init__(self, database_path: str | Path) -> None:
        self._database_path = Path(database_path)
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def create(self, run: Run) -> Run:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO runs(run_id, job_id, status, started_at, completed_at, records_read, "
                "records_written, records_failed, retry_count, error_summary) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                self._parameters(run),
            )
        return run

    def update(self, run: Run) -> Run:
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE runs SET status = ?, completed_at = ?, records_read = ?, records_written = ?, "
                "records_failed = ?, retry_count = ?, error_summary = ? WHERE run_id = ?",
                (
                    run.status.value,
                    self._encode_datetime(run.completed_at),
                    run.records_read,
                    run.records_written,
                    run.records_failed,
                    run.retry_count,
                    run.error_summary,
                    str(run.run_id),
                ),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"run does not exist: {run.run_id}")
        return run

    def get(self, run_id: UUID) -> Run | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT run_id, job_id, status, started_at, completed_at, records_read, records_written, "
                "records_failed, retry_count, error_summary FROM runs WHERE run_id = ?",
                (str(run_id),),
            ).fetchone()
        if row is None:
            return None
        return Run(
            run_id=UUID(row[0]),
            job_id=row[1],
            status=RunStatus(row[2]),
            started_at=self._decode_datetime(row[3]),
            completed_at=None if row[4] is None else self._decode_datetime(row[4]),
            records_read=row[5],
            records_written=row[6],
            records_failed=row[7],
            retry_count=row[8],
            error_summary=row[9],
        )

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS runs ("
                "run_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, "
                "completed_at TEXT, records_read INTEGER NOT NULL, records_written INTEGER NOT NULL, "
                "records_failed INTEGER NOT NULL, retry_count INTEGER NOT NULL, error_summary TEXT)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS runs_job_started ON runs(job_id, started_at)"
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._database_path)
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _parameters(self, run: Run) -> tuple[object, ...]:
        return (
            str(run.run_id),
            run.job_id,
            run.status.value,
            self._encode_datetime(run.started_at),
            self._encode_datetime(run.completed_at),
            run.records_read,
            run.records_written,
            run.records_failed,
            run.retry_count,
            run.error_summary,
        )

    def _encode_datetime(self, value: datetime | None) -> str | None:
        return None if value is None else value.isoformat()

    def _decode_datetime(self, value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
