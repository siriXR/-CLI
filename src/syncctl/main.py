"""Executable command-line entry point for syncctl."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from syncctl.cli import EXIT_EXECUTION_FAILURE, EXIT_USAGE_ERROR, SyncCtlCli
from syncctl.config.errors import ConfigurationError
from syncctl.runtime import build_service


def main(argv: Sequence[str] | None = None) -> int:
    """Parses process-level options, assembles dependencies, then delegates to the business CLI."""
    parser = argparse.ArgumentParser(
        prog="syncctl",
        description="Synchronize incremental data with durable local state.",
    )
    parser.add_argument("--config", required=True, type=Path, help="path to a JSON job configuration")
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path(".syncctl-state"),
        help="directory for local SQLite state and JSONL events (default: .syncctl-state)",
    )
    parser.add_argument(
        "--memory-data",
        type=Path,
        help="optional JSON fixture that enables the local memory demonstration driver",
    )
    options, command_arguments = parser.parse_known_args(argv)
    try:
        service = build_service(options.config, options.state_dir, memory_fixture_path=options.memory_data)
    except ConfigurationError as error:
        print(error, file=sys.stderr)
        return EXIT_USAGE_ERROR
    except OSError as error:
        print(f"unable to initialize local state: {error}", file=sys.stderr)
        return EXIT_EXECUTION_FAILURE
    return SyncCtlCli(service).run(command_arguments)


if __name__ == "__main__":
    raise SystemExit(main())
