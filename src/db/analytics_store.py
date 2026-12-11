"""Optional analytical store mirroring for the AI Intelligence Pipeline.

Safeguards
----------
* Importing this module creates nothing: no database file, no connection and no
  directory. Every entry point must be called explicitly.
* The existing JSON/CSV datasets stay the primary storage. This module does not
  read, migrate, move or delete them; callers pass already-loaded records.
* A pre-existing database file is never overwritten unless ``overwrite=True``.
* DuckDB is optional. It is imported lazily and never required for the normal
  pipeline to run.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

__all__ = [
    "sqlite_available",
    "duckdb_available",
    "flatten_record",
    "mirror_datasets_to_sqlite",
    "mirror_datasets_to_duckdb",
]


def sqlite_available() -> bool:
    """SQLite ships with Python's standard library, so it is always present."""
    return True


def duckdb_available() -> bool:
    """Return True only when the optional ``duckdb`` package can be imported."""
    try:
        import duckdb  # noqa: F401
    except ImportError:
        return False
    return True


def flatten_record(record: dict[str, Any]) -> dict[str, Any]:
    """Flatten a nested record to dot-notation columns (lists become strings).

    Mirrors the flattening used by the CSV exporter so the mirror stays
    column-compatible with the existing exports.
    """

    result: dict[str, Any] = {}

    def walk(value: Any, prefix: str = "") -> None:

        if isinstance(value, dict):

            for key, val in value.items():

                new_prefix = f"{prefix}.{key}" if prefix else key
                walk(val, new_prefix)

        elif isinstance(value, list):

            result[prefix] = ", ".join(str(item) for item in value)

        else:

            result[prefix] = value

    walk(record)

    return result


def _table_identifier(name: str) -> str:
    """Sanitize a dataset name into a safe SQL table identifier."""

    safe = "".join(
        char if (char.isalnum() or char == "_") else "_"
        for char in str(name)
    )

    if not safe or safe[0].isdigit():

        safe = "t_" + safe

    return safe


def _guard_db_path(db_path: str, overwrite: bool) -> None:
    """Refuse accidental creation/overwrite so activation stays explicit."""

    if not db_path:

        raise ValueError(
            "db_path is required; the analytical store is opt-in."
        )

    if os.path.exists(db_path) and not overwrite:

        raise FileExistsError(
            "Refusing to overwrite existing database: "
            f"{db_path}. Pass overwrite=True to replace it."
        )


def _prepare(datasets: dict[str, list[dict[str, Any]]]):
    """Build per-dataset column lists and flattened rows (skips empties)."""

    tables = {}

    for name, records in datasets.items():

        if not records:

            continue

        rows = [flatten_record(record) for record in records]
        columns = sorted({key for row in rows for key in row})
        tables[name] = (columns, rows)

    return tables


def mirror_datasets_to_sqlite(
    datasets: dict[str, list[dict[str, Any]]],
    db_path: str,
    overwrite: bool = False,
) -> dict[str, int]:
    """Explicitly mirror ``datasets`` into a SQLite file at ``db_path``.

    Returns a mapping of ``{table_name: row_count}``. Raises ``FileExistsError``
    when the target already exists and ``overwrite`` is False.
    """

    _guard_db_path(db_path, overwrite)

    connection = sqlite3.connect(db_path)

    try:

        summary: dict[str, int] = {}

        for name, (columns, rows) in _prepare(datasets).items():

            table = _table_identifier(name)
            column_defs = ", ".join(f'"{column}" TEXT' for column in columns)
            column_list = ", ".join(f'"{column}"' for column in columns)
            placeholders = ", ".join("?" for _ in columns)

            connection.execute(
                f'CREATE TABLE IF NOT EXISTS "{table}" ({column_defs})'
            )

            for row in rows:

                connection.execute(
                    f'INSERT INTO "{table}" ({column_list}) VALUES ({placeholders})',
                    [row.get(column) for column in columns],
                )

            summary[table] = len(rows)

        connection.commit()

        return summary

    finally:

        connection.close()


def mirror_datasets_to_duckdb(
    datasets: dict[str, list[dict[str, Any]]],
    db_path: str,
    overwrite: bool = False,
) -> dict[str, int]:
    """Explicitly mirror ``datasets`` into a DuckDB file at ``db_path``.

    DuckDB is optional; a clear error is raised when it is not installed.
    """

    if not duckdb_available():

        raise RuntimeError(
            "duckdb is not installed; the DuckDB mirror is optional and does not "
            "affect normal pipeline operation."
        )

    import duckdb

    _guard_db_path(db_path, overwrite)

    connection = duckdb.connect(db_path)

    try:

        summary: dict[str, int] = {}

        for name, (columns, rows) in _prepare(datasets).items():

            table = _table_identifier(name)
            column_defs = ", ".join(f'"{column}" VARCHAR' for column in columns)
            column_list = ", ".join(f'"{column}"' for column in columns)
            placeholders = ", ".join("?" for _ in columns)

            connection.execute(
                f'CREATE TABLE IF NOT EXISTS "{table}" ({column_defs})'
            )

            for row in rows:

                connection.execute(
                    f'INSERT INTO "{table}" ({column_list}) VALUES ({placeholders})',
                    [None if row.get(column) is None else str(row.get(column)) for column in columns],
                )

            summary[table] = len(rows)

        return summary

    finally:

        connection.close()
