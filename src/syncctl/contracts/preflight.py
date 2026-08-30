from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from syncctl.domain.models import ConnectionRef, Issue
from syncctl.domain.schema import TableSchema


class DatabaseInspector(Protocol):
    """Performs read-only connectivity, permission, metadata, and index probes."""

    def check_connection(self, connection: ConnectionRef, secret: str) -> Sequence[Issue]:
        ...

    def describe_table(
        self, connection: ConnectionRef, secret: str, table_name: str
    ) -> TableSchema | None:
        ...

    def has_index(
        self,
        connection: ConnectionRef,
        secret: str,
        table_name: str,
        fields: Sequence[str],
    ) -> bool:
        ...

    def has_unique_index(
        self, connection: ConnectionRef, secret: str, table_name: str, field: str
    ) -> bool:
        ...


class ConversionCatalog(Protocol):
    """Answers whether a named, configured field conversion can support two database types."""

    def supports(self, conversion_name: str, source_type: str, target_type: str) -> bool:
        ...
