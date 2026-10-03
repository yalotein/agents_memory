"""Tiny idempotent migration runner for the agents_memory schema.

Applies every ``*.sql`` migration shipped as package data of
``extensions.memory`` (lexicographic order) inside a transaction, recording
applied filenames in ``agents_memory.schema_migrations`` so re-running is a
no-op. Migrations are loaded through :func:`importlib.resources.files`, so a
non-editable (wheel) install resolves them exactly like a source checkout —
which only works if the ``migrations/*.sql`` files are declared as package
data (see ``[tool.setuptools.package-data]`` in pyproject.toml). Runs as
**am_migrate** via ``AGENTS_MEMORY_MIGRATE_DSN`` (the DDL owner role) — NOT the
runtime ``am_app`` role.

If no ``*.sql`` migrations are discoverable this is a HARD error: an install
that ships no migrations is broken and must never report success.

Usage::

    python -m extensions.memory.migrate            # apply pending migrations
    python -m extensions.memory.migrate --status   # list applied/pending only

The DSN is read from ``AGENTS_MEMORY_MIGRATE_DSN`` in the environment, falling
back to the ``secrets.env`` file at the repo root. The raw ``postgresql://`` DSN
is rewritten to the ``postgresql+psycopg://`` SQLAlchemy/psycopg-3 scheme.
"""

from __future__ import annotations

import sys
from importlib.resources import files
from importlib.resources.abc import Traversable

from sqlalchemy import create_engine, text

from ._dsn import MIGRATE_DSN_ENV, resolve_dsn

SCHEMA = "agents_memory"


def _migrations_resources() -> Traversable:
    """The ``migrations/`` resource directory inside the installed package."""
    return files("extensions.memory").joinpath("migrations")


def _resolve_migrate_dsn() -> str:
    # Migrations must run as the am_migrate DDL role.
    return resolve_dsn(MIGRATE_DSN_ENV)


def _discover() -> list[Traversable]:
    """Return every migration resource, ordered lexicographically by filename.

    Hard error when nothing is found: a package install that ships no
    ``*.sql`` migrations is broken, and silently "succeeding" would leave the
    schema uncreated while claiming otherwise.
    """
    migrations = _migrations_resources()
    if not migrations.is_dir():
        raise RuntimeError(
            "extensions.memory has no migrations/ resource directory "
            f"(resolved to {migrations!r}); the install is missing its "
            "packaged migrations data"
        )
    found = sorted(
        (r for r in migrations.iterdir() if r.name.endswith(".sql")),
        key=lambda r: r.name,
    )
    if not found:
        raise RuntimeError(
            "extensions.memory ships no .sql migrations under migrations/; "
            "the packaged install is missing its migration files"
        )
    return found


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
    pending = _discover()  # hard-fail on empty discovery BEFORE touching the DB
    engine = create_engine(_resolve_migrate_dsn(), future=True)
    newly_applied: list[str] = []
    try:
        with engine.begin() as conn:
            _ensure_tracking_table(conn)
            already = _applied(conn)
            for resource in pending:
                if resource.name in already:
                    continue
                sql = resource.read_text()
                # exec_driver_sql sends the whole file as one multi-statement
                # script to psycopg (supports multiple ';'-separated DDL stmts).
                conn.exec_driver_sql(sql)
                conn.execute(
                    text(f"INSERT INTO {SCHEMA}.schema_migrations (filename) VALUES (:f)"),
                    {"f": resource.name},
                )
                newly_applied.append(resource.name)
                if echo:
                    print(f"applied {resource.name}")
        if echo and not newly_applied:
            print("no pending migrations")
    finally:
        engine.dispose()
    return newly_applied


def status() -> None:
    pending = _discover()  # same hard-fail as apply
    engine = create_engine(_resolve_migrate_dsn(), future=True)
    try:
        with engine.connect() as conn:
            _ensure_tracking_table(conn)
            conn.commit()
            already = _applied(conn)
        for resource in pending:
            mark = "applied" if resource.name in already else "pending"
            print(f"[{mark}] {resource.name}")
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if "--status" in argv:
            status()
        else:
            apply_migrations()
    except RuntimeError as exc:
        print(f"migrate: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
