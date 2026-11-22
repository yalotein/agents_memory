"""One-shot move of legacy memory projections into the hidden memory datasets.

Before 0.1.3 every memory projection (``<event_id>.txt``) was uploaded into the
workspace's documents dataset, next to user files. 0.1.3 writes projections to
a hidden per-workspace memory dataset instead. This tool moves what is left:

* a projection whose event is still live is downloaded, re-uploaded through
  ``upsert_memory`` (memory dataset) and only then deleted from the documents
  dataset;
* a projection whose event is no longer live (forgotten, redacted) is deleted;
* every other document — user files, unknown ``<uuid>.txt`` names — is never
  touched.

It also binds each scope's legacy documents dataset (``scope_datasets``, 0012)
when run with ``--apply``. A dry run calls no write method and binds nothing.

Run: ``python -m agents_memory.memory.move_projections [--apply] [--json]``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from typing import Any

import sqlalchemy as sa

_PROJECTION_NAME = re.compile(r"^[0-9a-f-]{36}\.txt$")

_SCOPES_SQL = """
SELECT tenant FROM agents_memory.teams
UNION SELECT tenant FROM agents_memory.api_keys
UNION SELECT DISTINCT tenant FROM agents_memory.memories
UNION SELECT DISTINCT tenant FROM agents_memory.document_annotations
"""

_EVENTS_SQL = """
SELECT e.id::text FROM agents_memory.investigation_events e
WHERE e.tenant = :t AND e.id = ANY(CAST(:ids AS uuid[]))
"""

_LIVE_SQL = """
SELECT e.id::text FROM unnest(CAST(:ids AS uuid[])) AS e(id)
WHERE EXISTS (SELECT 1 FROM agents_memory.memories m
              WHERE m.event_id = e.id AND m.tenant = :t AND m.status = 'active')
   OR EXISTS (SELECT 1 FROM agents_memory.findings f WHERE f.event_id = e.id AND f.tenant = :t)
   OR EXISTS (SELECT 1 FROM agents_memory.ruled_out r WHERE r.event_id = e.id AND r.tenant = :t)
   OR EXISTS (SELECT 1 FROM agents_memory.claim_provenance p
              LEFT JOIN agents_memory.claim_content c ON c.id = p.content_id
              WHERE p.event_id = e.id AND p.tenant = :t AND NOT COALESCE(c.redacted, false))
"""


def _event_stem(name: str) -> str | None:
    """The canonical event id a projection file name carries, else ``None``."""
    if not _PROJECTION_NAME.match(name):
        return None
    stem = name[:-4]
    try:
        return stem if str(uuid.UUID(stem)) == stem else None
    except ValueError:
        return None


def _move_scope(conn: sa.Connection, index: Any, scope: str, apply: bool, s: dict) -> None:
    listing = index.list_corpus_documents(scope, bind=apply)
    if listing is None:
        s["failures"] += 1
        return
    if not listing.get("complete", True):
        s["failures"] += 1  # a partial listing: rerun once RAGFlow lists everything
    ds = listing["dataset_id"]
    candidates = {stem: d for d in listing["documents"] if (stem := _event_stem(d.get("name", "")))}
    if not candidates:
        return
    ids = list(candidates)
    events = {r[0] for r in conn.execute(sa.text(_EVENTS_SQL), {"t": scope, "ids": ids})}
    if not events:
        return
    live = {r[0] for r in conn.execute(sa.text(_LIVE_SQL), {"t": scope, "ids": sorted(events)})}
    for event_id in sorted(events):
        d = candidates[event_id]
        if event_id not in live:
            if apply and not index.delete_corpus_document(ds, d["document_id"]):
                s["failures"] += 1
                continue
            s["deleted_stale"] += 1
            continue
        if apply:
            blob = index.download_document(ds, d["document_id"])
            if blob is None or not index.upsert_memory(
                scope, event_id, blob.decode("utf-8", errors="replace"), d.get("meta_fields") or {}
            ):
                s["failures"] += 1  # the documents copy stays until a rerun moves it
                continue
            if not index.delete_corpus_document(ds, d["document_id"]):
                s["failures"] += 1
                continue
        s["moved"] += 1


def move_projections(bind: sa.Engine | sa.Connection, index: Any, *, apply: bool) -> dict[str, Any]:
    """Move every scope's legacy projections; returns the counts summary."""
    if isinstance(bind, sa.Engine):
        with bind.connect() as conn:
            return move_projections(conn, index, apply=apply)
    conn = bind
    s: dict[str, Any] = {
        "scopes": 0,
        "bound": 0,
        "moved": 0,
        "deleted_stale": 0,
        "failures": 0,
        "skipped_active": 0,
        "unbound_with_annotations": [],
    }
    scopes = sorted(r[0] for r in conn.execute(sa.text(_SCOPES_SQL)) if r[0])
    annotated = {
        r[0]
        for r in conn.execute(
            sa.text("SELECT DISTINCT tenant FROM agents_memory.document_annotations")
        )
    }
    for scope in scopes:
        s["scopes"] += 1
        row = index.tenants.status_of(scope) if getattr(index, "tenants", None) else None
        if row is not None and row.status == "active":  # its documents left the shared tenant
            s["skipped_active"] += 1
            continue
        # A legacy name already bound to another scope (squatted) resolves to None.
        if index.find_dataset(scope, bind=apply) is None:
            if scope in annotated:
                s["unbound_with_annotations"].append(scope)
            continue
        s["bound"] += 1
        _move_scope(conn, index, scope, apply, s)
    return s


def _engine() -> sa.Engine:
    """The maintenance (am_maint) engine: the move walks every scope, which RLS hides from am_app."""
    from . import db
    from ._dsn import maint_dsn

    return db.create_engine(maint_dsn())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents_memory.memory.move_projections",
        description="Move legacy memory projections out of the workspace document datasets.",
    )
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)

    from .ragflow_index import RagflowIndex
    from .repo import MemoryRepo

    index = RagflowIndex.from_env()
    if index.is_noop:
        print("RAGFLOW_API_KEY is not set", file=sys.stderr)
        return 1
    engine = _engine()
    try:
        index.attach_bindings(MemoryRepo(engine))
        summary = move_projections(engine, index, apply=args.apply)
    finally:
        engine.dispose()
    if args.json:
        print(json.dumps(summary, sort_keys=True))
    else:
        mode = "applied" if args.apply else "dry run"
        print(
            f"{mode}: scopes={summary['scopes']} bound={summary['bound']}"
            f" moved={summary['moved']} deleted_stale={summary['deleted_stale']}"
            f" failures={summary['failures']} skipped_active={summary['skipped_active']}"
            f" unbound_with_annotations={len(summary['unbound_with_annotations'])}"
        )
    return 1 if summary["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
