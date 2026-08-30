from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class ColumnSchema:
    """Database metadata needed by preflight; it deliberately contains no record values."""

    name: str
    data_type: str
    nullable: bool


@dataclass(frozen=True, slots=True)
class TableSchema:
    """Read-only description of a source or target table."""

    table_name: str
    columns: Mapping[str, ColumnSchema]
