"""Index outbox (RC-43): durable, retried copies of memories into the RAGFlow index.

``python -m agents_memory.memory.index_outbox status | drain | rebuild --workspace <id>``

A memory, finding, ruled-out direction or claim gets a row in ``index_outbox`` (migration
0021) in the same transaction as the write. The writing process tries the copy first and
deletes the row when it is confirmed; on failure, or when its queue is full or it dies, the
row stays. ``drain`` retries every due row with backoff, and ``rebuild`` re-enqueues every
row of one workspace and drains it. The text is read from the source row at copy time, so a
forgotten memory or a redacted claim is never copied again. Run as ``am_maint`` (every
workspace's rows); the compose ``index-outbox`` ops service runs ``drain``. Exit code 0 when
nothing failed, 1 when a copy failed, 2 on a usage or configuration error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa

from .repo_models import SCHEMA

OUTBOX = f"{SCHEMA}.index_outbox"

# Every row that has an index copy, with the text and metadata the write path sends
# (repo_memories.record_memory, repo_investigations.record_*).
_SOURCES = f"""
    SELECT event_id, tenant, user_id, content AS body,
           jsonb_build_object('namespace', namespace, 'thread_id', thread_id,
                              'kind', kind, 'status', status, 'memory_id', id::text) AS meta
      FROM {SCHEMA}.memories WHERE status = 'active' AND content IS NOT NULL
    UNION ALL
    SELECT event_id, tenant, user_id, summary,
           jsonb_build_object('namespace', 'investigation', 'thread_id', investigation_id::text,
                              'kind', 'finding', 'status', status)
      FROM {SCHEMA}.findings
    UNION ALL
    SELECT event_id, tenant, user_id, direction,
           jsonb_build_object('namespace', 'investigation', 'thread_id', investigation_id::text,
                              'kind', 'ruled_out', 'reason', reason)
      FROM {SCHEMA}.ruled_out
    UNION ALL
    SELECT p.event_id, p.tenant, p.user_id, p.claim,
           jsonb_build_object('namespace', 'investigation', 'thread_id', p.investigation_id::text,
                              'kind', 'claim_provenance', 'stance', p.stance)
      FROM {SCHEMA}.claim_provenance p LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
     WHERE c.redacted IS NOT TRUE
"""


def enqueue(conn: sa.Connection, *, tenant: str, user: str, event_id: str) -> None:
    """Record that ``event_id`` needs an index copy (inside the write's transaction)."""
    conn.execute(
        sa.text(
            f"INSERT INTO {OUTBOX} (event_id, tenant, user_id) VALUES (:e, :t, :u)"
            " ON CONFLICT (event_id) DO NOTHING"
        ),
        {"e": event_id, "t": tenant, "u": user},
    )


def settle(conn: sa.Connection, event_id: str, error: str | None) -> None:
    """Delete a confirmed row; on ``error`` count the attempt and back off 2^n minutes (max 6 h)."""
    if error is None:
        conn.execute(sa.text(f"DELETE FROM {OUTBOX} WHERE event_id = :e"), {"e": event_id})
        return
    conn.execute(
        sa.text(
            f"UPDATE {OUTBOX} SET attempts = attempts + 1, last_error = :err,"
            " next_attempt_at = now() + interval '1 minute' * least(power(2, attempts), 360)"
            " WHERE event_id = :e"
        ),
        {"e": event_id, "err": error[:200]},
    )


@contextmanager
def _tx(bind: sa.Engine | sa.Connection) -> Iterator[sa.Connection]:
    if isinstance(bind, sa.Connection):
        with bind.begin_nested():
            yield bind
        return
    with bind.begin() as conn:
        yield conn


def status(bind: sa.Engine | sa.Connection) -> dict[str, Any]:
    """Backlog: rows waiting, rows that failed at least once, rows due now, the oldest row."""
    with _tx(bind) as conn:
        row = conn.execute(
            sa.text(
                f"SELECT count(*), count(*) FILTER (WHERE attempts > 0),"
                f" count(*) FILTER (WHERE next_attempt_at <= now()), min(created_at) FROM {OUTBOX}"
            )
        ).one()
    return {
        "pending": row[0],
        "failing": row[1],
        "due": row[2],
        "oldest": row[3].isoformat() if row[3] else None,
    }


def drain(
    bind: sa.Engine | sa.Connection, index: Any, *, tenant: str | None = None, batch: int = 100
) -> dict[str, int]:
    """Copy every due row (of ``tenant`` when given); a failed copy backs off and stays.

    A row whose source is gone, forgotten or redacted is dropped without a copy, and its index
    copy is deleted; the source is checked again after each copy, so a forget that lands while
    the copy runs is not undone. Two drains at once may copy one row twice; ``upsert_memory``
    replaces, so that is harmless.
    """
    counts = {"copied": 0, "failed": 0, "skipped": 0}
    while True:
        with _tx(bind) as conn:
            rows = conn.execute(
                sa.text(
                    f"SELECT o.event_id, o.tenant, s.body, s.meta FROM {OUTBOX} o"
                    f" LEFT JOIN ({_SOURCES}) s ON s.event_id = o.event_id"
                    " WHERE o.next_attempt_at <= now() AND (CAST(:t AS text) IS NULL OR o.tenant = :t)"
                    " ORDER BY o.next_attempt_at LIMIT :n"
                ),
                {"t": tenant, "n": batch},
            ).all()
        for event_id, row_tenant, body, meta in rows:
            error: str | None = None
            try:  # the type only: exception text can carry URLs and hostnames
                if (
                    body is not None
                    and index.upsert_memory(row_tenant, str(event_id), body, dict(meta)) is not True
                ):
                    error = "no_success"
                elif not _has_source(
                    bind, event_id
                ):  # gone, or forgotten/redacted while the copy ran
                    body = None
                    if index.delete_memory(row_tenant, str(event_id)) is not True:
                        error = "no_success"
            except Exception as exc:
                error = type(exc).__name__
            counts["failed" if error else "skipped" if body is None else "copied"] += 1
            with _tx(bind) as conn:
                settle(conn, str(event_id), error)
        if len(rows) < batch:  # failed rows moved into the future, so the loop ends
            return counts


def has_source(conn: sa.Connection, event_id: Any) -> bool:
    """Whether ``event_id`` still has a row to copy: not gone, forgotten or redacted. Read on
    ``conn``, so under row-level security it is the caller's context that decides what is seen."""
    return (
        conn.execute(
            sa.text(f"SELECT 1 FROM ({_SOURCES}) s WHERE s.event_id = :e"), {"e": event_id}
        ).first()
        is not None
    )


def _has_source(bind: sa.Engine | sa.Connection, event_id: Any) -> bool:
    with _tx(bind) as conn:
        return has_source(conn, event_id)


def rebuild(bind: sa.Engine | sa.Connection, index: Any, *, tenant: str) -> dict[str, int]:
    """Re-enqueue every indexed row of ``tenant`` as due now, then drain that workspace."""
    with _tx(bind) as conn:
        queued = conn.execute(
            sa.text(
                f"INSERT INTO {OUTBOX} (event_id, tenant, user_id, next_attempt_at)"
                f" SELECT event_id, tenant, user_id, now() FROM ({_SOURCES}) s WHERE s.tenant = :t"
                " ON CONFLICT (event_id) DO UPDATE SET next_attempt_at = now()"
            ),
            {"t": tenant},
        ).rowcount
    return {"queued": queued, **drain(bind, index, tenant=tenant)}


def _engine() -> sa.Engine:
    """The maintenance (am_maint) engine: every workspace's rows, which RLS hides from am_app."""
    from . import db
    from ._dsn import maint_dsn

    return db.create_engine(maint_dsn())


def main(argv: list[str] | None = None) -> int:
    from .ragflow_index import RagflowIndex
    from .repo import MemoryRepo

    parser = argparse.ArgumentParser(prog="index_outbox", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="print the backlog")
    sub.add_parser("drain", help="retry every due copy")
    sub.add_parser("rebuild", help="copy every row of one workspace again").add_argument(
        "--workspace", required=True, help="the workspace id (a user id or team_<32 hex>)"
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        engine = _engine()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        if args.action == "status":
            print(json.dumps(status(engine)))
            return 0
        index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
        if getattr(index, "is_noop", False):
            print(
                "error: RAGFLOW_API_KEY is not set; there is no index to copy into", file=sys.stderr
            )
            return 2
        result = (
            rebuild(engine, index, tenant=args.workspace)
            if args.action == "rebuild"
            else drain(engine, index)
        )
    finally:
        engine.dispose()
    print(json.dumps(result))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
