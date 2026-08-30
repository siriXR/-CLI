from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator, Mapping
from uuid import UUID

from syncctl.checkpoint.errors import CheckpointRepositoryError
from syncctl.contracts.sync import CheckpointRepository
from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import (
    Checkpoint,
    CheckpointAuditEvent,
    CheckpointResetRequest,
    CompositeWatermarkPosition,
    JobSpec,
    PrimaryKeyPosition,
    SyncPlan,
    SyncPosition,
    WriteResult,
)


class SqliteCheckpointRepository(CheckpointRepository):
    """Stores the latest safe position and an append-only audit trail in SQLite."""

    def __init__(self, database_path: str | Path) -> None:
        self._database_path = Path(database_path)
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def get_latest(self, job_id: str) -> Checkpoint | None:
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT job_id, position_json, high_watermark_json, configuration_version, committed_at "
                    "FROM checkpoints WHERE job_id = ?",
                    (job_id,),
                ).fetchone()
        except sqlite3.Error as error:
            raise CheckpointRepositoryError("could not read checkpoint storage") from error
        return None if row is None else self._checkpoint_from_row(row)

    def commit(self, job: JobSpec, plan: SyncPlan, result: WriteResult) -> Checkpoint:
        self._validate_commit_request(job, plan, result)
        assert plan.high_watermark is not None
        now = datetime.now(timezone.utc)
        try:
            with self._transaction() as connection:
                current = self._select_checkpoint(connection, job.job_id)
                if current is not None:
                    self._ensure_same_configuration(current, job)
                    if self._compare(job, result.highest_committed_position, current.position) <= 0:
                        return current

                checkpoint = Checkpoint(
                    job_id=job.job_id,
                    position=result.highest_committed_position,
                    high_watermark=plan.high_watermark,
                    configuration_version=job.configuration_version,
                    committed_at=now,
                )
                self._upsert_checkpoint(connection, checkpoint)
                self._append_audit_event(
                    connection,
                    job_id=job.job_id,
                    action="commit",
                    old_position=None if current is None else current.position,
                    new_position=checkpoint.position,
                    configuration_version=job.configuration_version,
                    actor="sync-engine",
                    occurred_at=now,
                )
                return checkpoint
        except sqlite3.Error as error:
            raise CheckpointRepositoryError("could not persist checkpoint") from error

    def reset(self, request: CheckpointResetRequest) -> Checkpoint:
        self._validate_reset_request(request)
        try:
            with self._transaction() as connection:
                current = self._select_checkpoint(connection, request.job_id)
                checkpoint = Checkpoint(
                    job_id=request.job_id,
                    position=request.new_position,
                    high_watermark=request.new_position,
                    configuration_version=request.configuration_version,
                    committed_at=request.requested_at,
                )
                self._upsert_checkpoint(connection, checkpoint)
                self._append_audit_event(
                    connection,
                    job_id=request.job_id,
                    action="reset",
                    old_position=None if current is None else current.position,
                    new_position=request.new_position,
                    configuration_version=request.configuration_version,
                    actor=request.requested_by,
                    occurred_at=request.requested_at,
                )
                return checkpoint
        except sqlite3.Error as error:
            raise CheckpointRepositoryError("could not reset checkpoint") from error

    def list_audit_events(self, job_id: str) -> list[CheckpointAuditEvent]:
        """Returns audit history for inspection; normal sync flow never needs this method."""
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT event_id, job_id, action, old_position_json, new_position_json, "
                    "configuration_version, actor, occurred_at FROM checkpoint_audit "
                    "WHERE job_id = ? ORDER BY event_id",
                    (job_id,),
                ).fetchall()
        except sqlite3.Error as error:
            raise CheckpointRepositoryError("could not read checkpoint audit history") from error
        return [self._audit_event_from_row(row) for row in rows]

    def _initialize(self) -> None:
        try:
            with self._connection() as connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS checkpoints (
                        job_id TEXT PRIMARY KEY,
                        position_json TEXT NOT NULL,
                        high_watermark_json TEXT NOT NULL,
                        configuration_version TEXT NOT NULL,
                        committed_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS checkpoint_audit (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        old_position_json TEXT,
                        new_position_json TEXT NOT NULL,
                        configuration_version TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        occurred_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS checkpoint_audit_job_event
                    ON checkpoint_audit(job_id, event_id);
                    """
                )
        except sqlite3.Error as error:
            raise CheckpointRepositoryError("could not initialize checkpoint storage") from error

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._database_path)
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._database_path, isolation_level=None)
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _validate_commit_request(self, job: JobSpec, plan: SyncPlan, result: WriteResult) -> None:
        if plan.job_id != job.job_id:
            raise CheckpointRepositoryError("sync plan belongs to a different job")
        if result.run_id != plan.run_id:
            raise CheckpointRepositoryError("write result does not belong to the sync plan")
        if result.records_written <= 0:
            raise CheckpointRepositoryError("cannot commit a checkpoint for an empty write result")
        if plan.high_watermark is None:
            raise CheckpointRepositoryError("a checkpoint commit requires a plan high watermark")
        self._validate_position_type(job, result.highest_committed_position, "write result position")
        self._validate_position_type(job, plan.high_watermark, "plan high watermark")
        if plan.start_position is not None:
            self._validate_position_type(job, plan.start_position, "plan start position")
            if self._compare(job, result.highest_committed_position, plan.start_position) <= 0:
                raise CheckpointRepositoryError("write result position must advance beyond the plan start")
        if self._compare(job, result.highest_committed_position, plan.high_watermark) > 0:
            raise CheckpointRepositoryError("write result position exceeds the fixed plan high watermark")

    def _validate_reset_request(self, request: CheckpointResetRequest) -> None:
        if not request.job_id.strip() or not request.configuration_version.strip():
            raise CheckpointRepositoryError("checkpoint reset requires job and configuration identifiers")
        if not request.requested_by.strip():
            raise CheckpointRepositoryError("checkpoint reset requires an operator identity")
        if request.requested_at.tzinfo is None:
            raise CheckpointRepositoryError("checkpoint reset time must include a timezone")

    def _ensure_same_configuration(self, current: Checkpoint, job: JobSpec) -> None:
        if current.configuration_version != job.configuration_version:
            raise CheckpointRepositoryError(
                "stored checkpoint configuration differs from the current job; reset explicitly"
            )

    def _validate_position_type(self, job: JobSpec, position: SyncPosition, name: str) -> None:
        if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
            if not isinstance(position, PrimaryKeyPosition):
                raise CheckpointRepositoryError(f"{name} must be a primary-key position")
            return
        if not isinstance(position, CompositeWatermarkPosition):
            raise CheckpointRepositoryError(f"{name} must be a composite watermark position")
        if position.updated_at.tzinfo is None:
            raise CheckpointRepositoryError(f"{name} timestamp must include a timezone")

    def _compare(self, job: JobSpec, left: SyncPosition, right: SyncPosition) -> int:
        self._validate_position_type(job, left, "left position")
        self._validate_position_type(job, right, "right position")
        left_key = self._sort_key(left)
        right_key = self._sort_key(right)
        return (left_key > right_key) - (left_key < right_key)

    def _sort_key(self, position: SyncPosition) -> tuple[Any, ...]:
        primary_key = self._primary_key_sort_value(position.primary_key_value)
        if isinstance(position, PrimaryKeyPosition):
            return (primary_key,)
        return (position.updated_at, primary_key)

    def _primary_key_sort_value(self, value: str) -> tuple[int, Any]:
        try:
            return (0, Decimal(value))
        except InvalidOperation:
            return (1, value)

    def _select_checkpoint(self, connection: sqlite3.Connection, job_id: str) -> Checkpoint | None:
        row = connection.execute(
            "SELECT job_id, position_json, high_watermark_json, configuration_version, committed_at "
            "FROM checkpoints WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        return None if row is None else self._checkpoint_from_row(row)

    def _upsert_checkpoint(self, connection: sqlite3.Connection, checkpoint: Checkpoint) -> None:
        connection.execute(
            "INSERT INTO checkpoints(job_id, position_json, high_watermark_json, configuration_version, committed_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(job_id) DO UPDATE SET position_json = excluded.position_json, "
            "high_watermark_json = excluded.high_watermark_json, "
            "configuration_version = excluded.configuration_version, committed_at = excluded.committed_at",
            (
                checkpoint.job_id,
                self._encode_position(checkpoint.position),
                self._encode_position(checkpoint.high_watermark),
                checkpoint.configuration_version,
                self._encode_datetime(checkpoint.committed_at),
            ),
        )

    def _append_audit_event(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        action: str,
        old_position: SyncPosition | None,
        new_position: SyncPosition,
        configuration_version: str,
        actor: str,
        occurred_at: datetime,
    ) -> None:
        connection.execute(
            "INSERT INTO checkpoint_audit(job_id, action, old_position_json, new_position_json, "
            "configuration_version, actor, occurred_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                action,
                None if old_position is None else self._encode_position(old_position),
                self._encode_position(new_position),
                configuration_version,
                actor,
                self._encode_datetime(occurred_at),
            ),
        )

    def _checkpoint_from_row(self, row: tuple[Any, ...]) -> Checkpoint:
        return Checkpoint(
            job_id=str(row[0]),
            position=self._decode_position(str(row[1])),
            high_watermark=self._decode_position(str(row[2])),
            configuration_version=str(row[3]),
            committed_at=self._decode_datetime(str(row[4])),
        )

    def _audit_event_from_row(self, row: tuple[Any, ...]) -> CheckpointAuditEvent:
        return CheckpointAuditEvent(
            event_id=int(row[0]),
            job_id=str(row[1]),
            action=str(row[2]),
            old_position=None if row[3] is None else self._decode_position(str(row[3])),
            new_position=self._decode_position(str(row[4])),
            configuration_version=str(row[5]),
            actor=str(row[6]),
            occurred_at=self._decode_datetime(str(row[7])),
        )

    def _encode_position(self, position: SyncPosition) -> str:
        if isinstance(position, PrimaryKeyPosition):
            value: Mapping[str, str] = {"kind": "primary_key", "primary_key_value": position.primary_key_value}
        else:
            value = {
                "kind": "composite_watermark",
                "updated_at": self._encode_datetime(position.updated_at),
                "primary_key_value": position.primary_key_value,
            }
        return json.dumps(value, separators=(",", ":"), sort_keys=True)

    def _decode_position(self, encoded: str) -> SyncPosition:
        try:
            value = json.loads(encoded)
            if not isinstance(value, dict):
                raise ValueError("position must be an object")
            primary_key = value["primary_key_value"]
            if not isinstance(primary_key, str):
                raise ValueError("primary key must be a string")
            if value.get("kind") == "primary_key":
                return PrimaryKeyPosition(primary_key)
            if value.get("kind") == "composite_watermark":
                return CompositeWatermarkPosition(
                    updated_at=self._decode_datetime(value["updated_at"]),
                    primary_key_value=primary_key,
                )
            raise ValueError("unsupported position kind")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise CheckpointRepositoryError("checkpoint storage contains an invalid position") from error

    def _encode_datetime(self, value: datetime) -> str:
        if value.tzinfo is None:
            raise CheckpointRepositoryError("checkpoint timestamps must include a timezone")
        return value.isoformat()

    def _decode_datetime(self, value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise CheckpointRepositoryError("checkpoint storage contains an invalid timestamp") from error
        if parsed.tzinfo is None:
            raise CheckpointRepositoryError("checkpoint storage contains a timezone-free timestamp")
        return parsed
