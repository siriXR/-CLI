"""Composition root: creates the concrete dependencies used by the command-line process."""

from __future__ import annotations

import getpass
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from syncctl.application.engine import SyncEngine
from syncctl.application.orchestrator import OperatorIdentity, TaskOrchestrator
from syncctl.checkpoint.sqlite import SqliteCheckpointRepository
from syncctl.config.loader import JsonConfigurationLoader
from syncctl.config.models import LoadedConfiguration
from syncctl.config.secrets import EnvironmentSecretResolver
from syncctl.contracts.incremental import SourceWatermarkReader
from syncctl.contracts.preflight import DatabaseInspector
from syncctl.contracts.sync import JobLock, SourceConnector, TargetConnector
from syncctl.domain.enums import Severity
from syncctl.domain.models import ConnectionRef, Issue, JobSpec, SyncPosition, WatermarkSnapshot
from syncctl.domain.schema import TableSchema
from syncctl.incremental.planner import IncrementalPlanner
from syncctl.observability.events import JsonLineEventLogger
from syncctl.observability.runs import SqliteRunRepository
from syncctl.preflight.validator import PreflightValidator
from syncctl.transform.converter import BuiltinConversionCatalog
from syncctl.transform.mapper import MappingBatchTransformer
from syncctl.transform.reporter import InMemoryBatchErrorReporter


class CurrentOperatorIdentity(OperatorIdentity):
    """Uses the operating-system account for audited checkpoint resets."""

    def current_operator(self) -> str:
        return getpass.getuser() or "unknown-local-operator"


class ProcessJobLock(JobLock):
    """Protects against duplicate jobs inside one CLI process; distributed locking is a later adapter."""

    def __init__(self) -> None:
        self._active_job_ids: set[str] = set()
        self._lock = Lock()

    def acquire(self, job_id: str, run_id) -> None:
        with self._lock:
            if job_id in self._active_job_ids:
                raise RuntimeError(f"job is already running: {job_id}")
            self._active_job_ids.add(job_id)

    def release(self, job_id: str, run_id) -> None:
        with self._lock:
            self._active_job_ids.discard(job_id)


class UnavailableDatabaseInspector(DatabaseInspector):
    """Produces an actionable preflight error until a real database-driver adapter is installed."""

    def check_connection(self, connection: ConnectionRef, secret: str) -> list[Issue]:
        return [
            Issue(
                code="DRIVER_NOT_AVAILABLE",
                message=(
                    f"connection '{connection.name}' uses driver '{connection.driver}', "
                    "but this MVP has no database-driver adapter installed"
                ),
                severity=Severity.ERROR,
            )
        ]

    def describe_table(
        self, connection: ConnectionRef, secret: str, table_name: str
    ) -> TableSchema | None:
        return None

    def has_index(
        self, connection: ConnectionRef, secret: str, table_name: str, fields: list[str]
    ) -> bool:
        return False

    def has_unique_index(
        self, connection: ConnectionRef, secret: str, table_name: str, field: str
    ) -> bool:
        return False


class UnavailableSourceWatermarkReader(SourceWatermarkReader):
    def capture(self, job: JobSpec, start_position: SyncPosition | None) -> WatermarkSnapshot:
        raise RuntimeError(
            f"no source watermark reader is installed for driver '{job.source.driver}'"
        )


class UnavailableSourceConnector(SourceConnector):
    def open_reader(self, job: JobSpec):
        raise RuntimeError(f"no source connector is installed for driver '{job.source.driver}'")


class UnavailableTargetConnector(TargetConnector):
    def open_writer(self, job: JobSpec):
        raise RuntimeError(f"no target connector is installed for driver '{job.target.driver}'")


@dataclass(frozen=True, slots=True)
class RuntimeIntegrations:
    """Optional driver adapters; tests or future database packages provide these at the boundary."""

    inspector: DatabaseInspector
    watermark_reader: SourceWatermarkReader
    source_connector: SourceConnector
    target_connector: TargetConnector


def default_integrations() -> RuntimeIntegrations:
    """Returns safe placeholders that prevent unsupported drivers from executing."""
    return RuntimeIntegrations(
        inspector=UnavailableDatabaseInspector(),
        watermark_reader=UnavailableSourceWatermarkReader(),
        source_connector=UnavailableSourceConnector(),
        target_connector=UnavailableTargetConnector(),
    )


def build_service(
    configuration_path: Path,
    state_directory: Path,
    integrations: RuntimeIntegrations | None = None,
    memory_fixture_path: Path | None = None,
) -> TaskOrchestrator:
    """Builds the complete application graph for one CLI process without exposing secret values."""
    configuration: LoadedConfiguration = JsonConfigurationLoader().load(configuration_path)
    if integrations is not None and memory_fixture_path is not None:
        raise ValueError("provide integrations or a memory fixture, not both")
    if memory_fixture_path is not None:
        from syncctl.memory import build_memory_integrations

        selected = build_memory_integrations(configuration, memory_fixture_path)
    else:
        selected = integrations or default_integrations()
    state_directory.mkdir(parents=True, exist_ok=True)

    conversions = BuiltinConversionCatalog()
    validator = PreflightValidator(
        inspector=selected.inspector,
        secret_resolver=EnvironmentSecretResolver(),
        conversions=conversions,
    )
    checkpoints = SqliteCheckpointRepository(state_directory / "checkpoints.sqlite3")
    runs = SqliteRunRepository(state_directory / "runs.sqlite3")
    engine = SyncEngine(
        validator=validator,
        planner=IncrementalPlanner(selected.watermark_reader),
        source_connector=selected.source_connector,
        target_connector=selected.target_connector,
        checkpoint_repository=checkpoints,
        run_repository=runs,
        job_lock=ProcessJobLock(),
        transformer=MappingBatchTransformer(conversions),
        error_reporter=InMemoryBatchErrorReporter(),
        event_logger=JsonLineEventLogger(state_directory / "events.jsonl"),
    )
    return TaskOrchestrator(
        jobs=configuration,
        validator=validator,
        planner=IncrementalPlanner(selected.watermark_reader),
        engine=engine,
        checkpoints=checkpoints,
        runs=runs,
        operator_identity=CurrentOperatorIdentity(),
    )
