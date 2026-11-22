"""Corpus half of team retention: RAGFlow documents and annotations.

Documents are purged only when the team opted in (``document_retention_days``).
Every documents dataset of the workspace (default and named, P11-7) is handled
the same way. Per expired document: RAGFlow REST delete first, then one
``corpus_retention_purged`` audit event (idempotency key
``retention:<dataset_id>:<document_id>``), then the document's annotations.
Age basis is RAGFlow ``create_time`` (ingest time); an undated document is
never purged. A failed delete skips only that document and is retried next
run; the dataset always survives. Annotations are also purged by age (once per
run) and, on a complete listing, as orphans of each listed dataset. A dry run
only counts.
An archived team is purged completely by :func:`purge_archived_team`.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from . import retention as _ret
from . import scope_datasets
from .errors import MemoryError
from .ragflow_index import scoped

logger = logging.getLogger(__name__)

_ANNOTATIONS = "agents_memory.document_annotations"
# Child tables first: claim_provenance references sources.
_ARCHIVE_TABLES = (
    "claim_provenance",
    "sources",
    "findings",
    "ruled_out",
    "prompt_templates",
    "document_annotations",
)


def _purge_corpus_document(index: Any, dataset_id: str, document_id: str) -> bool:
    """Purge one corpus document from RAGFlow first; True only on success.

    True on success or already-gone; exceptions are swallowed to False so a
    failing delete skips only that document (retried next run).
    """
    if index is None:
        return False
    try:
        return bool(index.delete_corpus_document(dataset_id, document_id))
    except Exception:
        return False


def _is_aged(team: str, doc: dict[str, Any], cutoff_ts: float) -> bool:
    create_time = doc.get("create_time")
    try:
        return create_time is not None and float(create_time) < cutoff_ts
    except (TypeError, ValueError):
        # An undated document can never be shown older than the window.
        logger.warning(
            "enforce(%r): corpus document %r has unparseable create_time %r — keeping it",
            team,
            doc.get("document_id"),
            create_time,
        )
        return False


def enforce_documents(
    bind: sa.Engine | sa.Connection,
    index: Any,
    *,
    team: str,
    dataset_id: str,
    actor: str | None,
    document_cutoff: datetime | None,
    run_investigation_id: str,
    dry_run: bool,
) -> dict[str, Any]:
    """List one documents dataset read-only; purge expired documents when opted in.

    ``live_document_ids`` is the listing minus the documents purged (or, in a
    dry run, that would be purged); ``None`` when the listing is incomplete or
    unavailable, so no caller treats a partial page as the corpus.
    """
    out: dict[str, Any] = {
        "documents": 0,
        "corpus_purged": 0,
        "corpus_failures": 0,
        "annotations_purged": 0,
        "live_document_ids": None,
    }
    try:  # documents live in the team's own tenant once it is active
        index = scoped(index, team, write=not dry_run)
    except MemoryError:  # preparing: retried next run
        return out
    corpus = index.list_corpus_documents(team, dataset_id=dataset_id)
    if not corpus:  # unavailable, or deleted out of band: nothing to purge here
        return out
    listed = [str(d["document_id"]) for d in corpus["documents"]]
    expired = []
    if document_cutoff is not None:
        cutoff_ts = document_cutoff.timestamp()
        expired = [d for d in corpus["documents"] if _is_aged(team, d, cutoff_ts)]
    out["documents"] = len(expired)
    gone: set[str] = set()
    with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
        if dry_run:
            gone = {str(d["document_id"]) for d in expired}
            if not corpus.get("complete") and gone:
                # Without a complete listing the orphan sweep will not count these.
                out["annotations_purged"] = conn.execute(
                    text(
                        f"SELECT count(*) FROM {_ANNOTATIONS} WHERE tenant = :team "
                        "AND dataset_id = :ds AND document_id = ANY(:docs)"
                    ),
                    {"team": team, "ds": dataset_id, "docs": sorted(gone)},
                ).scalar_one()
        for doc in [] if dry_run else expired:
            document_id = doc["document_id"]
            if not _purge_corpus_document(index, dataset_id, document_id):
                out["corpus_failures"] += 1
                continue
            _ret._append_audit(
                conn,
                tenant=team,
                user_id=actor or _ret._SYSTEM_ACTOR,
                investigation_id=run_investigation_id,
                verb=_ret.VERB_CORPUS_PURGED,
                payload={
                    "dataset_id": dataset_id,
                    "document_id": document_id,
                    "name": doc.get("name"),
                    "create_time": doc.get("create_time"),
                },
                idempotency_key=f"retention:{dataset_id}:{document_id}",
            )
            out["corpus_purged"] += 1
            gone.add(str(document_id))
            out["annotations_purged"] += conn.execute(
                text(
                    f"DELETE FROM {_ANNOTATIONS} WHERE tenant = :team "
                    "AND dataset_id = :ds AND document_id = :doc"
                ),
                {"team": team, "ds": dataset_id, "doc": document_id},
            ).rowcount
    if corpus.get("complete"):
        out["live_document_ids"] = [d for d in listed if d not in gone]
    return out


def enforce_datasets(
    bind: sa.Engine | sa.Connection,
    index: Any,
    *,
    team: str,
    actor: str | None,
    document_cutoff: datetime | None,
    cutoff: datetime,
    run_investigation_id: str,
    dry_run: bool,
) -> dict[str, Any]:
    """Run :func:`enforce_documents` and the orphan sweep over every documents
    dataset of the workspace; counts are summed. ``complete`` is ``True`` only
    when every dataset was listed completely."""
    with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
        rows = scope_datasets.list_workspace_datasets(conn, [team])
    out: dict[str, Any] = {
        "datasets": len(rows),
        "documents": 0,
        "corpus_purged": 0,
        "corpus_failures": 0,
        "annotations_purged": 0,
        "complete": True,
    }
    for row in rows:
        docs = enforce_documents(
            bind,
            index,
            team=team,
            dataset_id=row["dataset_id"],
            actor=actor,
            document_cutoff=document_cutoff,
            run_investigation_id=run_investigation_id,
            dry_run=dry_run,
        )
        for key in ("documents", "corpus_purged", "corpus_failures", "annotations_purged"):
            out[key] += docs[key]
        out["complete"] = out["complete"] and docs["live_document_ids"] is not None
        out["annotations_purged"] += sweep_orphan_annotations(
            bind,
            team=team,
            dataset_id=row["dataset_id"],
            live_document_ids=docs["live_document_ids"],
            dry_run=dry_run,
            aged_before=cutoff,
            actor=actor,
        )
    return out


def sweep_aged_annotations(
    bind: sa.Engine | sa.Connection,
    *,
    team: str,
    cutoff: datetime,
    dry_run: bool,
    actor: str | None = None,
) -> int:
    """Purge (a dry run counts) the team's annotations older than ``cutoff``, in every dataset."""
    verb = "SELECT count(*)" if dry_run else "DELETE"
    with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
        result = conn.execute(
            text(f"{verb} FROM {_ANNOTATIONS} WHERE tenant = :team AND created_at < :cutoff"),
            {"team": team, "cutoff": cutoff},
        )
        return int(result.scalar_one() if dry_run else result.rowcount)


def sweep_orphan_annotations(
    bind: sa.Engine | sa.Connection,
    *,
    team: str,
    dataset_id: str,
    live_document_ids: list[str] | None,
    dry_run: bool,
    aged_before: datetime | None = None,
    actor: str | None = None,
) -> int:
    """Purge (a dry run counts) annotations of ``dataset_id`` on documents no
    longer in its complete listing; ``None`` (incomplete) touches nothing.
    Annotations older than ``aged_before`` are left to the age sweep, so a
    dry run never counts one annotation twice."""
    if live_document_ids is None:
        return 0
    verb = "SELECT count(*)" if dry_run else "DELETE"
    aged = " AND created_at >= :aged" if aged_before is not None else ""
    with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
        result = conn.execute(
            text(
                f"{verb} FROM {_ANNOTATIONS} WHERE tenant = :team AND dataset_id = :ds"
                f" AND document_id <> ALL(:live){aged}"
            ),
            {"team": team, "ds": dataset_id, "live": live_document_ids, "aged": aged_before},
        )
        return int(result.scalar_one() if dry_run else result.rowcount)


def purge_archived_team(
    bind: sa.Engine | sa.Connection,
    index: Any,
    *,
    team: str,
    complete_listing: bool,
    failures: int,
    dry_run: bool,
    actor: str | None = None,
) -> dict[str, int]:
    """Delete an archived team's remaining tenant rows, then its RAGFlow datasets.

    Rows go in one transaction (the ``investigation_events`` ledger survives).
    Datasets (every documents row of the workspace, default and named, plus the
    memory dataset) are deleted only after a clean run (``failures == 0``) with
    complete corpus listings; a binding is dropped only once its dataset is
    gone, so a failed delete is retried next run. The tenant is retired only
    after every binding is gone. A dry run returns the would-be counts.
    """
    out = {"rows_purged": 0, "datasets_deleted": 0}
    with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
        if dry_run:
            out["rows_purged"] = sum(
                conn.execute(
                    text(f"SELECT count(*) FROM agents_memory.{t} WHERE tenant = :team"),
                    {"team": team},
                ).scalar_one()
                for t in _ARCHIVE_TABLES
            )
        else:
            content_ids = (
                conn.execute(
                    text(
                        "SELECT content_id FROM agents_memory.claim_provenance"
                        " WHERE tenant = :team AND content_id IS NOT NULL"
                    ),
                    {"team": team},
                )
                .scalars()
                .all()
            )
            for t in _ARCHIVE_TABLES:
                out["rows_purged"] += conn.execute(
                    text(f"DELETE FROM agents_memory.{t} WHERE tenant = :team"), {"team": team}
                ).rowcount
            if content_ids:
                conn.execute(text(_ret._CLAIM_CONTENT_ORPHAN_SWEEP), {"ids": list(content_ids)})
        # (scope_id, purpose, dataset_id): every documents row, then the memory dataset.
        bound = [
            (r["scope_id"], "documents", r["dataset_id"])
            for r in scope_datasets.list_workspace_datasets(conn, [team])
        ]
        memory = scope_datasets.bound_dataset_id(conn, team, "memory")
        if memory is not None:
            bound.append((team, "memory", memory))
    deletable = not failures and complete_listing
    if dry_run:
        out["datasets_deleted"] = len(bound) if deletable else 0
        return out
    for scope_id, purpose, dataset_id in bound if deletable else ():
        try:  # documents through the team's own tenant token; memory on the service key
            view = scoped(index, team, write=True) if purpose == "documents" else index
            gone = bool(view.delete_dataset(dataset_id))
        except Exception:
            gone = False
        if gone:
            with _ret._batch_scope(bind, tenant=team, user=actor) as conn:
                scope_datasets.unbind_dataset(conn, scope_id, purpose)
            out["datasets_deleted"] += 1
    tenants = getattr(index, "tenants", None)
    if tenants is not None and deletable and out["datasets_deleted"] == len(bound):
        tenants.on_purge(
            team, user=actor
        )  # after every row is unbound: retiring drops the token and its keys
    return out
