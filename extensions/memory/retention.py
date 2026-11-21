"""Per-team retention policies and enforcement (M6).

Owns the only reads and writes of ``agents_memory.team_policies`` and the
enforce loop behind ``am teams retention set|enforce``. Enforcement hard-
deletes team memories older than the window (index copy first, then the
store row, then a ``memory_retention_purged`` audit event), sweeps orphaned
``claim_content``, delegates the team corpus and annotations to
:mod:`retention_documents`, and ends with one ``memory_retention_enforced``
summary event. Ledger rows are never deleted; reruns are idempotent; a team
without a policy is a no-op. Setting a policy is owner-gated with a closed
``WORKSPACE_NOT_AVAILABLE`` envelope. Operator semantics:
``docs/usage/operations.md#scheduled-retention-enforcement``.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from . import ragflow_index, retention_documents, rls, teams
from .errors import MemoryError, MemoryErrorCode, ValidationError

logger = logging.getLogger(__name__)

SCHEMA = "agents_memory"

# Verbs written to the append-only investigation_events ledger (the
# repo.py precedent: small, explicit, event_version pins the payload schema).
VERB_RETENTION_PURGED = "memory_retention_purged"
VERB_RETENTION_ENFORCED = "memory_retention_enforced"
# Corpus half (2026-09-29 T2): one event per purged team-corpus document.
VERB_CORPUS_PURGED = "corpus_retention_purged"
_EVENT_VERSION = 1

# Bounded per-transaction batch, so a huge backlog never holds one giant
# transaction open. Callers may lower it; raising it is their risk.
DEFAULT_BATCH_SIZE = 200

# System actor recorded as the ledger user_id when enforce_team_retention is
# called without an operator (the CLI always passes --by).
_SYSTEM_ACTOR = "retention"

# claim_content is tenanted (0018), so under RLS the sweep sees only this team's rows; only
# the captured ids are candidates, and a row a surviving reference points at is never touched.
_CLAIM_CONTENT_ORPHAN_SWEEP = (
    "DELETE FROM agents_memory.claim_content c "
    "WHERE c.id = ANY(:ids) "
    "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
    "                WHERE p.content_id = c.id) "
    "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
    "                WHERE m.content_id = c.id)"
)


class RetentionError(MemoryError):
    """Base class for retention-policy errors (the closed envelope)."""


class TeamRetentionNotFound(RetentionError):
    """Closed ``WORKSPACE_NOT_AVAILABLE``: the team does not exist OR the actor
    is not an owner.

    The two are deliberately indistinguishable (design T2) — a non-member
    learns nothing about the team's existence. The message matches the
    resolver/mint-time closed envelope byte-for-byte.
    """

    code = MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


def _validate_team(team: str) -> str:
    if not team or not teams.TEAM_ID_RE.match(team):
        raise ValidationError(
            "team must look like 'team_' + 32 lowercase hex chars",
            details={"field": "team"},
        )
    return team


def _validate_days(days: Any, field: str = "days") -> int:
    try:
        days_int = int(days)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"{field} must be a positive integer",
            details={"field": field},
        ) from exc
    if days_int <= 0:
        raise ValidationError(
            f"{field} must be a positive integer",
            details={"field": field},
        )
    return days_int


def get_team_retention(conn: sa.Connection, *, team: str, actor: str) -> dict[str, Any]:
    """Read the policy only after verifying current membership on the same connection."""
    from .teams import assert_membership

    assert_membership(conn, team=team, user_id=actor)
    days, document_days, _ = _fetch_policy(conn, team)
    return {"team": team, "retention_days": days, "document_retention_days": document_days}


def set_team_retention(
    conn: sa.Connection,
    *,
    team: str,
    days: Any,
    actor: str,
    document_days: Any = None,
) -> dict[str, Any]:
    """Insert or update the team's retention policy (owner-gated).

    ``actor`` must hold an OWNER membership for the team — the role is read
    on the SAME connection/transaction as the upsert (design §4.6: resolve-
    time data is never trusted), so a demote mid-request cannot slip in.
    A missing team, a non-owner membership, and no membership at all all
    raise the same closed :class:`TeamRetentionNotFound` (T2).

    ``document_days`` opts team corpus documents into purging; ``None``
    keeps documents. Returns ``{team, retention_days,
    document_retention_days, set_by}``.
    """
    _validate_team(team)
    days_int = _validate_days(days)
    document_days_int = (
        None if document_days is None else _validate_days(document_days, "document_days")
    )

    owner = conn.execute(
        text(
            f"""
            SELECT t.tenant
            FROM {SCHEMA}.teams t
            JOIN {SCHEMA}.memberships m
              ON m.tenant = t.tenant
             AND m.user_id = :actor
             AND m.role = 'owner'
            WHERE t.tenant = :team
            """
        ),
        {"team": team, "actor": actor},
    ).first()
    if owner is None:
        # Closed envelope: identical for "no such team" and "not an owner".
        raise TeamRetentionNotFound()

    # The 0008 CHECK (retention_days > 0) is the database backstop; the
    # trigger bumps updated_at on the UPDATE arm. set_by is stamped from the
    # gated actor — never from caller-supplied row data.
    row = conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.team_policies
                (tenant, retention_days, document_retention_days, set_by)
            VALUES (:team, :days, :document_days, :actor)
            ON CONFLICT (tenant) DO UPDATE
            SET retention_days = EXCLUDED.retention_days,
                document_retention_days = EXCLUDED.document_retention_days,
                set_by = EXCLUDED.set_by
            RETURNING tenant, retention_days, document_retention_days, set_by
            """
        ),
        {"team": team, "days": days_int, "document_days": document_days_int, "actor": actor},
    ).one()
    return {
        "team": str(row.tenant),
        "retention_days": int(row.retention_days),
        "document_retention_days": row.document_retention_days,
        "set_by": row.set_by,
    }


@contextmanager
def _batch_scope(bind: sa.Engine | sa.Connection, *, tenant: str, user: str | None) -> Iterator[sa.Connection]:
    """One batch transaction in the checked ``(tenant, user)`` context (:func:`rls.connect`).

    Engine bind (the live path): a real committing transaction per batch, so a bounded
    backlog never holds one giant transaction open. Connection bind (the test recipe): a
    SAVEPOINT inside the caller's transaction, rolled back with it.
    """
    with rls.connect(bind, tenant=tenant, user=user) as conn:
        yield conn
        if not isinstance(bind, sa.Connection):
            conn.commit()


def _append_audit(
    conn: sa.Connection,
    *,
    tenant: str,
    user_id: str,
    investigation_id: str,
    verb: str,
    payload: dict[str, Any],
    idempotency_key: str | None,
) -> None:
    """Append one row to the append-only ledger — the repo ``_append_event``
    contract verbatim (same columns, same partial-unique ON CONFLICT, same
    event_version), so retention events dedupe and replay exactly like every
    other memory event."""
    conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.investigation_events
                (investigation_id, tenant, user_id, verb, event_version,
                 payload, idempotency_key)
            VALUES
                (:investigation_id, :tenant, :user_id, :verb, :event_version,
                 CAST(:payload_json AS jsonb), :idempotency_key)
            ON CONFLICT (tenant, user_id, investigation_id, idempotency_key)
                WHERE idempotency_key IS NOT NULL
                DO NOTHING
            """
        ),
        {
            "investigation_id": investigation_id,
            "tenant": tenant,
            "user_id": user_id,
            "verb": verb,
            "event_version": _EVENT_VERSION,
            "payload_json": json.dumps(payload),
            "idempotency_key": idempotency_key,
        },
    )


def _purge_index_copy(index: Any, team: str, event_id: Any) -> bool:
    """Purge one embedded index copy FIRST; True only on apparent success.

    Mirrors :meth:`RagflowIndex.delete_memory`'s contract — True on success
    or already-gone, False on degradation — and swallows exceptions to False
    so a failing index SKIPS the store delete (the row is retried next run)
    instead of failing the batch or stranding an orphan.
    """
    if index is None:
        return False
    try:
        return bool(index.delete_memory(team, str(event_id)))
    except Exception:
        return False


def enforce_team_retention(
    bind: sa.Engine | sa.Connection,
    index: Any,
    *,
    team: str,
    actor: str | None = None,
    dry_run: bool = True,
    batch_size: int = DEFAULT_BATCH_SIZE,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Purge the team's memories, opted-in documents and annotations.

    ``dry_run`` (the default) only counts: no deleting index call, no store
    delete, no ledger row. No policy row is a pure no-op. Otherwise memories
    with ``created_at < reference - retention_days`` (ANY status) are purged
    in bounded batches: index copy FIRST, then the store row, the per-row
    audit event and the ``claim_content`` orphan sweep. With a live index
    :func:`retention_documents.enforce_datasets` purges documents of every
    documents dataset only when ``document_retention_days`` is set, plus each
    completely listed dataset's orphan annotations; annotations are purged by
    age once per run. An archived team has zero windows and
    :func:`retention_documents.purge_archived_team` then deletes its remaining
    rows and every dataset. A real run ends with
    ONE summary event under a fresh per-run investigation id.

    Summary keys: ``team, actor, dry_run, cutoff, retention_days,
    document_retention_days, datasets, memories, documents, annotations_purged,
    failures, archived, rows_purged, datasets_deleted`` (0 in a dry run).
    The internal counters (``purged``, ``index_failures``, ``batches``,
    ``corpus_purged``, ``corpus_failures``) go to the ledger event only.
    ``reference_time`` is a clock seam for live gates only; a naive value
    is read as UTC.
    """
    _validate_team(team)
    if batch_size <= 0:
        raise ValidationError(
            "batch_size must be a positive integer",
            details={"field": "batch_size"},
        )

    # A non-member actor is refused by the context gate (NOT_FOUND) once RLS is enabled.
    with rls.connect(bind, tenant=team, user=actor) as conn:
        policy_days, document_days, archived = _fetch_policy(conn, team)
    index = ragflow_index.acting(index, actor)  # the team's binding reads run as the (member) actor
    index_noop = index is None or bool(getattr(index, "is_noop", False))
    summary: dict[str, Any] = {
        "team": team,
        "actor": actor,
        "dry_run": dry_run,
        "cutoff": None,
        "retention_days": policy_days,
        "document_retention_days": document_days,
        "datasets": 0,
        "memories": 0,
        "documents": 0,
        "annotations_purged": 0,
        "failures": 0,
        "purged": 0,
        "index_failures": 0,
        "batches": 0,
        "index_noop": index_noop,
        "corpus_purged": 0,
        "corpus_failures": 0,
        "archived": archived,
        "rows_purged": 0,
        "datasets_deleted": 0,
    }
    if policy_days is None:
        return _public(summary)

    if reference_time is not None and reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=UTC)
    reference = reference_time or datetime.now(UTC)
    # An archived team keeps nothing: both windows close at the reference time.
    cutoff = reference if archived else reference - timedelta(days=policy_days)
    document_cutoff = reference if archived else (
        reference - timedelta(days=document_days) if document_days is not None else None
    )
    summary["cutoff"] = cutoff.isoformat()
    # One fresh investigation id per RUN: the corpus purge events and the
    # summary event ride it together (corpus documents have no wedge-side
    # investigation of their own).
    run_investigation_id = str(uuid.uuid4())
    if dry_run:
        with _batch_scope(bind, tenant=team, user=actor) as conn:
            summary["memories"] = conn.execute(
                text(
                    f"SELECT count(*) FROM {SCHEMA}.memories "
                    "WHERE tenant = :team AND created_at < :cutoff"
                ),
                {"team": team, "cutoff": cutoff},
            ).scalar_one()
    else:
        _purge_memories(bind, index, team, actor, cutoff, batch_size, summary)
        summary["memories"] = summary["purged"] + summary["index_failures"]

    complete = False
    if not index_noop:
        docs = retention_documents.enforce_datasets(
            bind, index, team=team, actor=actor, document_cutoff=document_cutoff, cutoff=cutoff,
            run_investigation_id=run_investigation_id, dry_run=dry_run,
        )
        complete = docs.pop("complete")
        summary.update(docs)
    summary["annotations_purged"] += retention_documents.sweep_aged_annotations(
        bind, team=team, cutoff=cutoff, dry_run=dry_run, actor=actor
    )
    summary["failures"] = summary["index_failures"] + summary["corpus_failures"]
    if archived:
        summary.update(retention_documents.purge_archived_team(
            bind, index, team=team, complete_listing=complete,
            failures=summary["failures"], dry_run=dry_run, actor=actor,
        ))
    if dry_run:
        return _public(summary)

    # ONE summary event per run, under the fresh per-run investigation id.
    # The user_id is the operator (the CLI's --by); a system run records the
    # self-describing sentinel.
    with _batch_scope(bind, tenant=team, user=actor) as conn:
        _append_audit(
            conn,
            tenant=team,
            user_id=actor or _SYSTEM_ACTOR,
            investigation_id=run_investigation_id,
            verb=VERB_RETENTION_ENFORCED,
            payload={
                "purged": summary["purged"],
                "index_failures": summary["index_failures"],
                "batches": summary["batches"],
                "actor": actor,
                "corpus_purged": summary["corpus_purged"],
                "corpus_failures": summary["corpus_failures"],
                "memories": summary["memories"],
                "documents": summary["documents"],
                "annotations_purged": summary["annotations_purged"],
            },
            idempotency_key=None,
        )
    return _public(summary)


# Counters the 0.2 root retention alias returned; 0.3.0 keeps them internal (ledger payload only).
_INTERNAL_KEYS = frozenset({"purged", "index_failures", "batches", "index_noop", "corpus_purged", "corpus_failures"})


def _public(summary: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in summary.items() if k not in _INTERNAL_KEYS}


def _purge_memories(
    bind: sa.Engine | sa.Connection,
    index: Any,
    team: str,
    actor: str | None,
    cutoff: datetime,
    batch_size: int,
    summary: dict[str, Any],
) -> None:
    """The memory half of a real run: bounded batches, index copy first."""
    failed_ids: list[Any] = []  # rows whose index purge failed: retried NEXT run
    while True:
        with _batch_scope(bind, tenant=team, user=actor) as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT m.id, m.user_id, m.investigation_id, m.event_id,
                           m.content_id
                    FROM {SCHEMA}.memories m
                    WHERE m.tenant = :team
                      AND m.created_at < :cutoff
                      AND m.id <> ALL(:failed)
                    ORDER BY m.created_at, m.id
                    LIMIT :batch_size
                    """
                ),
                {
                    "team": team,
                    "cutoff": cutoff,
                    "batch_size": batch_size,
                    "failed": failed_ids,
                },
            ).all()
            if not rows:
                break
            summary["batches"] += 1
            purged_before = summary["purged"]

            # Capture the batch's content ids BEFORE the deletes so the
            # orphan sweep can only consider rows this batch touched.
            content_ids = [r.content_id for r in rows if r.content_id is not None]

            for r in rows:
                if not _purge_index_copy(index, team, r.event_id):
                    # Index first: the store row STAYS; the NEXT enforce run
                    # retries it (the id is excluded from the rest of THIS
                    # run, so a persistently failing index can never spin).
                    summary["index_failures"] += 1
                    failed_ids.append(r.id)
                    continue
                conn.execute(
                    text(
                        f"""
                        DELETE FROM {SCHEMA}.memories
                        WHERE id = :memory_id AND tenant = :team
                        """
                    ),
                    {"memory_id": str(r.id), "team": team},
                )
                _append_audit(
                    conn,
                    tenant=team,
                    user_id=r.user_id,
                    investigation_id=str(r.investigation_id),
                    verb=VERB_RETENTION_PURGED,
                    payload={"memory_id": str(r.id), "event_id": str(r.event_id)},
                    idempotency_key=f"retention:{r.id}",
                )
                summary["purged"] += 1

            if content_ids:
                conn.execute(
                    text(_CLAIM_CONTENT_ORPHAN_SWEEP), {"ids": content_ids}
                )

            if summary["purged"] == purged_before:
                # No progress: every remaining expired row failed its index
                # purge and survives for the NEXT run — break instead of
                # re-selecting the same batch forever.
                break


def _fetch_policy(conn: sa.Connection, team: str) -> tuple[int | None, int | None, bool]:
    """``(retention_days, document_retention_days, archived)``; no policy gives ``None`` days."""
    row = conn.execute(
        text(
            f"""
            SELECT p.retention_days, p.document_retention_days, t.archived_at IS NOT NULL
            FROM {SCHEMA}.team_policies p
            LEFT JOIN {SCHEMA}.teams t ON t.tenant = p.tenant
            WHERE p.tenant = :team
            """
        ),
        {"team": team},
    ).first()
    if row is None:
        return None, None, False
    return int(row[0]), (int(row[1]) if row[1] is not None else None), bool(row[2])
