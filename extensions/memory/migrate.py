"""Tiny idempotent migration runner for the agents_memory schema.

Applies every ``*.sql`` file in ``migrations/`` (lexicographic order) inside a
transaction, recording applied filenames in
``agents_memory.schema_migrations`` so re-running is a no-op. Runs as
**am_migrate** via ``AGENTS_MEMORY_MIGRATE_DSN`` (the DDL owner role) — NOT the
runtime ``am_app`` role.

Usage::

    python -m extensions.memory.migrate            # apply pending migrations
    python -m extensions.memory.migrate --status   # list applied/pending only

The DSN is read from ``AGENTS_MEMORY_MIGRATE_DSN`` in the environment, falling
back to the ``secrets.env`` file at the repo root. The raw ``postgresql://`` DSN
is rewritten to the ``postgresql+psycopg://`` SQLAlchemy/psycopg-3 scheme.
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from ._dsn import MIGRATE_DSN_ENV, resolve_dsn

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
SCHEMA = "agents_memory"


def _resolve_migrate_dsn() -> str:
    # Migrations must run as the am_migrate DDL role.
    return resolve_dsn(MIGRATE_DSN_ENV)


def _discover() -> list[Path]:
    if not MIGRATIONS_DIR.is_dir():
        return []
    return sorted(MIGRATIONS_DIR.glob("*.sql"))


def _ensure_tracking_table(conn) -> None:
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {SCHEMA}.schema_migrations (
                filename   text        PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
    )


def _applied(conn) -> set[str]:
    rows = conn.execute(text(f"SELECT filename FROM {SCHEMA}.schema_migrations")).all()
    return {r[0] for r in rows}


def apply_migrations(echo: bool = True) -> list[str]:
    """Apply all pending migrations. Returns the filenames that were applied."""
    engine = create_engine(_resolve_migrate_dsn(), future=True)
    newly_applied: list[str] = []
    try:
        with engine.begin() as conn:
            _ensure_tracking_table(conn)
            already = _applied(conn)
            for path in _discover():
                if path.name in already:
                    continue
                sql = path.read_text()
                # exec_driver_sql sends the whole file as one multi-statement
                # script to psycopg (supports multiple ';'-separated DDL stmts).
                conn.exec_driver_sql(sql)
                conn.execute(
                    text(f"INSERT INTO {SCHEMA}.schema_migrations (filename) VALUES (:f)"),
                    {"f": path.name},
                )
                newly_applied.append(path.name)
                if echo:
                    print(f"applied {path.name}")
        if echo and not newly_applied:
            print("no pending migrations")
    finally:
        engine.dispose()
    return newly_applied


def status() -> None:
    engine = create_engine(_resolve_migrate_dsn(), future=True)
    try:
        with engine.connect() as conn:
            _ensure_tracking_table(conn)
            conn.commit()
            already = _applied(conn)
        for path in _discover():
            mark = "applied" if path.name in already else "pending"
            print(f"[{mark}] {path.name}")
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--status" in argv:
        status()
    else:
        apply_migrations()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
