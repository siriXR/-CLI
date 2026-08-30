"""Command-line adapter for syncctl use cases."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from typing import Sequence
from uuid import UUID

from syncctl.application.errors import ApplicationError, JobNotFoundError
from syncctl.contracts.cli import CliApplicationService
from syncctl.domain.enums import RunStatus, Severity

EXIT_SUCCESS = 0
EXIT_EXECUTION_FAILURE = 1
EXIT_USAGE_ERROR = 2
EXIT_NOT_FOUND = 3


class SyncCtlCli:
    """Parses user commands, delegates work, renders output, and selects exit codes."""

    def __init__(self, service: CliApplicationService) -> None:
        self._service = service
        self._parser = self._build_parser()

    def run(self, argv: Sequence[str] | None = None) -> int:
        args = self._parser.parse_args(argv)
        try:
            if args.command == "validate":
                return self._validate(args.job)
            if args.command == "plan":
                return self._plan(args.job)
            if args.command == "sync":
                return self._sync(args.job)
            if args.command == "status":
                return self._status(args.run)
            if args.command == "checkpoint" and args.checkpoint_command == "show":
                return self._checkpoint_show(args.job)
            if args.command == "checkpoint" and args.checkpoint_command == "reset":
                return self._checkpoint_reset(args.job, args.position)
        except JobNotFoundError as error:
            print(error)
            return EXIT_NOT_FOUND
        except (ApplicationError, ValueError) as error:
            print(error)
            return EXIT_EXECUTION_FAILURE

        self._parser.error("unsupported command")
        return EXIT_USAGE_ERROR

    def _validate(self, job_name: str) -> int:
        report = self._service.validate_job(job_name)
        self._print_result(report)
        return (
            EXIT_EXECUTION_FAILURE
            if any(issue.severity is Severity.ERROR for issue in report.issues)
            else EXIT_SUCCESS
        )

    def _plan(self, job_name: str) -> int:
        self._print_result(self._service.plan_job(job_name))
        return EXIT_SUCCESS

    def _sync(self, job_name: str) -> int:
        run = self._service.synchronize_job(job_name)
        self._print_result(run)
        return EXIT_SUCCESS if run.status is RunStatus.SUCCEEDED else EXIT_EXECUTION_FAILURE

    def _status(self, run_id_text: str) -> int:
        run = self._service.get_run(UUID(run_id_text))
        if run is None:
            return self._not_found("run", run_id_text)
        self._print_result(run)
        return EXIT_SUCCESS

    def _checkpoint_show(self, job_name: str) -> int:
        checkpoint = self._service.get_checkpoint(job_name)
        if checkpoint is None:
            return self._not_found("checkpoint for job", job_name)
        self._print_result(checkpoint)
        return EXIT_SUCCESS

    def _checkpoint_reset(self, job_name: str, position_text: str) -> int:
        self._print_result(self._service.reset_checkpoint(job_name, position_text))
        return EXIT_SUCCESS

    def _not_found(self, resource: str, identifier: str) -> int:
        print(f"not found: {resource} '{identifier}'")
        return EXIT_NOT_FOUND

    def _print_result(self, result: object) -> None:
        print(json.dumps(asdict(result), default=str, ensure_ascii=False, sort_keys=True))

    def _build_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(
            prog="syncctl",
            description="Run and inspect incremental data synchronization jobs.",
        )
        commands = parser.add_subparsers(dest="command", required=True)

        validate = commands.add_parser("validate", help="validate a job without writing data")
        validate.add_argument("--job", required=True, help="configured job name")

        plan = commands.add_parser("plan", help="preview a job without writing data")
        plan.add_argument("--job", required=True, help="configured job name")

        sync = commands.add_parser("sync", help="execute a synchronization job")
        sync.add_argument("--job", required=True, help="configured job name")

        status = commands.add_parser("status", help="show one previous run")
        status.add_argument("--run", required=True, help="run identifier in UUID format")

        checkpoint = commands.add_parser("checkpoint", help="inspect or administer checkpoints")
        checkpoint_commands = checkpoint.add_subparsers(
            dest="checkpoint_command", required=True
        )
        checkpoint_show = checkpoint_commands.add_parser("show", help="show a job checkpoint")
        checkpoint_show.add_argument("--job", required=True, help="configured job name")

        checkpoint_reset = checkpoint_commands.add_parser(
            "reset", help="reset a checkpoint; this is an audited high-risk operation"
        )
        checkpoint_reset.add_argument("--job", required=True, help="configured job name")
        checkpoint_reset.add_argument("--to", dest="position", required=True, help="new position")
        checkpoint_reset.add_argument(
            "--confirm",
            required=True,
            action="store_true",
            help="required acknowledgement for checkpoint reset",
        )
        return parser
