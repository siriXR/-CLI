from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from syncctl.config.errors import ConfigurationError, SecretReferenceError
from syncctl.config.loader import JsonConfigurationLoader
from syncctl.config.secrets import EnvironmentSecretResolver
from syncctl.domain.enums import IncrementalMode


def valid_document() -> dict[str, object]:
    return {
        "connections": {
            "source": {"driver": "postgresql", "secret_reference": "env:SOURCE_URL"},
            "target": {"driver": "postgresql", "secret_reference": "env:TARGET_URL"},
        },
        "jobs": [
            {
                "job_id": "orders",
                "description": "Copy orders.",
                "source": "source",
                "target": "target",
                "source_table": "orders",
                "target_table": "orders_copy",
                "target_unique_key": "id",
                "incremental": {
                    "mode": "composite_watermark",
                    "primary_key_field": "id",
                    "updated_at_field": "updated_at",
                },
                "field_mappings": [{"source_field": "id", "target_field": "id"}],
                "execution": {
                    "batch_size": 100,
                    "max_concurrency": 1,
                    "queue_capacity": 1,
                    "timeout_seconds": 30,
                    "max_retry_attempts": 0,
                },
                "error_policy": "fail_run",
                "configuration_version": "v1",
            }
        ],
    }


class JsonConfigurationLoaderTests(unittest.TestCase):
    def write_json(self, document: dict[str, object]) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "jobs.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_loads_a_job_as_domain_data(self) -> None:
        configuration = JsonConfigurationLoader().load(self.write_json(valid_document()))
        job = configuration.get_job("orders")
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(IncrementalMode.COMPOSITE_WATERMARK, job.incremental.mode)
        self.assertEqual("env:SOURCE_URL", job.source.secret_reference)

    def test_rejects_literal_secret(self) -> None:
        document = valid_document()
        connections = document["connections"]
        assert isinstance(connections, dict)
        source = connections["source"]
        assert isinstance(source, dict)
        source["secret_reference"] = "postgresql://user:password@host/database"
        with self.assertRaises(SecretReferenceError):
            JsonConfigurationLoader().load(self.write_json(document))

    def test_rejects_composite_watermark_without_update_field(self) -> None:
        document = valid_document()
        jobs = document["jobs"]
        assert isinstance(jobs, list)
        job = jobs[0]
        assert isinstance(job, dict)
        incremental = job["incremental"]
        assert isinstance(incremental, dict)
        del incremental["updated_at_field"]
        with self.assertRaisesRegex(ConfigurationError, "updated_at_field"):
            JsonConfigurationLoader().load(self.write_json(document))


class EnvironmentSecretResolverTests(unittest.TestCase):
    def test_resolves_environment_reference_without_exposing_value_in_errors(self) -> None:
        resolver = EnvironmentSecretResolver({"SOURCE_URL": "secret-value"})
        self.assertEqual("secret-value", resolver.resolve("env:SOURCE_URL"))
        with self.assertRaisesRegex(SecretReferenceError, "TARGET_URL") as error:
            resolver.resolve("env:TARGET_URL")
        self.assertNotIn("secret-value", str(error.exception))
