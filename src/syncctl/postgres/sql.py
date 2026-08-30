"""Safe PostgreSQL SQL construction for the incremental synchronization contract."""

from __future__ import annotations

import re
from collections.abc import Sequence

from syncctl.domain.enums import IncrementalMode
from syncctl.domain.models import JobSpec

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def quote_identifier(name: str) -> str:
    """Quotes a simple PostgreSQL identifier and rejects unsafe dynamic SQL input."""
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"unsafe PostgreSQL identifier: {name!r}")
    return f'"{name}"'


def quote_table(name: str) -> str:
    """Quotes an optional schema-qualified table name, one validated part at a time."""
    parts = name.split(".")
    if len(parts) not in (1, 2):
        raise ValueError("PostgreSQL table name must be table or schema.table")
    return ".".join(quote_identifier(part) for part in parts)


def source_batch_query(job: JobSpec) -> str:
    """Builds parameterized keyset-pagination SQL; callers supply only %s values."""
    table = quote_table(job.source_table)
    key = quote_identifier(job.incremental.primary_key_field)
    if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
        return f"SELECT * FROM {table} WHERE {key} > %s AND {key} <= %s ORDER BY {key} ASC LIMIT %s"
    assert job.incremental.updated_at_field is not None
    updated = quote_identifier(job.incremental.updated_at_field)
    return (
        f"SELECT * FROM {table} WHERE ({updated}, {key}) > (%s, %s) "
        f"AND ({updated}, {key}) <= (%s, %s) ORDER BY {updated} ASC, {key} ASC LIMIT %s"
    )


def high_watermark_query(job: JobSpec) -> str:
    table = quote_table(job.source_table)
    key = quote_identifier(job.incremental.primary_key_field)
    if job.incremental.mode is IncrementalMode.PRIMARY_KEY:
        return f"SELECT {key} FROM {table} ORDER BY {key} DESC LIMIT 1"
    assert job.incremental.updated_at_field is not None
    updated = quote_identifier(job.incremental.updated_at_field)
    return f"SELECT {updated}, {key} FROM {table} ORDER BY {updated} DESC, {key} DESC LIMIT 1"


def upsert_query(job: JobSpec, target_fields: Sequence[str]) -> str:
    """Builds atomic PostgreSQL upsert SQL for an already transformed batch."""
    if not target_fields:
        raise ValueError("target upsert requires at least one field")
    if job.target_unique_key not in target_fields:
        raise ValueError("target unique key must be present in transformed fields")
    table = quote_table(job.target_table)
    fields = ", ".join(quote_identifier(field) for field in target_fields)
    values = ", ".join("%s" for _ in target_fields)
    unique_key = quote_identifier(job.target_unique_key)
    updates = ", ".join(
        f"{quote_identifier(field)} = EXCLUDED.{quote_identifier(field)}"
        for field in target_fields
        if field != job.target_unique_key
    )
    if not updates:
        updates = f"{unique_key} = EXCLUDED.{unique_key}"
    return (
        f"INSERT INTO {table} ({fields}) VALUES ({values}) "
        f"ON CONFLICT ({unique_key}) DO UPDATE SET {updates}"
    )
