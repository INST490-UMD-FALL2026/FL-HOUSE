"""Small helpers for the PostgreSQL database: connect using the FLHOUSE_DSN setting, apply
db/schema.sql and its migrations, and bulk-load rows with COPY.
"""

from __future__ import annotations
import os
from collections.abc import Iterable, Sequence
from pathlib import Path
import psycopg

DEFAULT_DSN = os.environ.get("FLHOUSE_DSN", "dbname=fl_house_dev")
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


def connect(dsn: str | None = None) -> psycopg.Connection:
    return psycopg.connect(dsn or DEFAULT_DSN)


def apply_schema(conn: psycopg.Connection) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
        for migration in sorted((SCHEMA_PATH.parent / "migrations").glob("*.sql")):
            cur.execute(migration.read_text(encoding="utf-8"))
    conn.commit()


def copy_rows(
    conn: psycopg.Connection, table: str, columns: Sequence[str], rows: Iterable[Sequence[object]]
) -> int:
    col_list = ", ".join(columns)
    count = 0
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({col_list}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
                count += 1
    return count
