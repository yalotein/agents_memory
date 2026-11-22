"""Tiny idempotent migration runner for the agents_memory schema.

Applies every ``*.sql`` migration shipped as package data of
``agents_memory.memory`` (lexicographic order) inside a transaction, recording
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

    python -m agents_memory.memory.migrate            # apply pending migrations
    python -m agents_memory.memory.migrate --status   # list applied/pending only
    python -m agents_memory.memory.migrate --to 0018_rls_prepare.sql   # stop after this file

The DSN is read from ``AGENTS_MEMORY_MIGRATE_DSN`` in the environment, falling
back to the ``secrets.env`` file at the repo root. The raw ``postgresql://`` DSN
is rewritten to the ``postgresql+psycopg://`` SQLAlchemy/psycopg-3 scheme.
"""

from __future__ import annotations

import argparse
import sys
from importlib.resources import files
from importlib.resources.abc import Traversable

from sqlalchemy import create_engine, text

from ._dsn import MIGRATE_DSN_ENV, resolve_dsn

SCHEMA = "agents_memory"


def _migrations_resources() -> Traversable:
    """The ``migrations/`` resource directory inside the installed package."""
    return files("agents_memory.memory").joinpath("migrations")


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
            "agents_memory.memory has no migrations/ resource directory "
            f"(resolved to {migrations!r}); the install is missing its "
            "packaged migrations data"
        )
    found = sorted(
        (r for r in migrations.iterdir() if r.name.endswith(".sql")),
        key=lambda r: r.name,
    )
    if not found:
        raise RuntimeError(
            "agents_memory.memory ships no .sql migrations under migrations/; "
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


def select_pending(names: list[str], applied: set[str], to: str | None) -> list[str]:
    """Names still to apply, in discovery order, up to and including ``to``."""
    if to is not None:
        if to not in names:
            raise ValueError(f"unknown migration: {to}")
        names = names[: names.index(to) + 1]
    return [n for n in names if n not in applied]


def _backfill_claim_ids(conn) -> None:
    """After 0024: give every existing claim_provenance row Python's claim_id() (idempotent)."""
    from .repo_reads import claim_id  # SQL's whitespace and case rules differ for non-ASCII

    last = "00000000-0000-0000-0000-000000000000"
    while True:
        rows = conn.execute(
            text(
                f"SELECT id, claim, claim_id FROM {SCHEMA}.claim_provenance"
                " WHERE id > CAST(:last AS uuid) ORDER BY id LIMIT 1000"
            ),
            {"last": last},
        ).all()
        if not rows:
            return
        stale = [{"id": r.id, "cid": cid} for r in rows if (cid := claim_id(r.claim)) != r.claim_id]
        if stale:
            conn.execute(
                text(f"UPDATE {SCHEMA}.claim_provenance SET claim_id = :cid WHERE id = :id"), stale
            )
        last = str(rows[-1].id)


_DATA_STEPS = {"0024_claim_id.sql": _backfill_claim_ids}  # Python run right after the file


def apply_migrations(echo: bool = True, to: str | None = None) -> list[str]:
    """Apply pending migrations (up to ``to``). Returns the filenames that were applied."""
    found = {r.name: r for r in _discover()}  # hard-fail on empty discovery BEFORE touching the DB
    select_pending(list(found), set(), to)  # unknown ``to`` fails before touching the DB
    engine = create_engine(_resolve_migrate_dsn(), future=True)
    newly_applied: list[str] = []
    try:
        with engine.begin() as conn:
            _ensure_tracking_table(conn)
            for name in select_pending(list(found), _applied(conn), to):
                resource = found[name]
                sql = resource.read_text()
                # exec_driver_sql sends the whole file as one multi-statement
                # script to psycopg (supports multiple ';'-separated DDL stmts).
                conn.exec_driver_sql(sql)
                if name in _DATA_STEPS:
                    _DATA_STEPS[name](conn)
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
    parser = argparse.ArgumentParser(prog="migrate")
    parser.add_argument("--status", action="store_true", help="list applied/pending only")
    parser.add_argument(
        "--to", metavar="FILENAME", help="apply pending files up to and including FILENAME"
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.status:
            status()
        else:
            apply_migrations(to=args.to)
    except ValueError as exc:
        print(f"migrate: error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"migrate: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
