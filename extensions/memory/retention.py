"""Per-team retention policies and enforcement (M6).

This module owns the ONLY code paths that read and write the 0008
``agents_memory.team_policies`` table, and the enforce loop that
hard-deletes expired team memories. It is used by the local-DSN admin CLI
verbs ``am teams retention set|enforce``.

The design contract (locked with the milestone):

* **Postgres is the source of truth.** Enforcement hard-deletes
  ``memories`` rows older than the team's retention window — the first
  hard-deletes in the store (``forget_memory`` is soft-delete only). Age is
  keyed on ``created_at`` — ``forget`` bumps ``updated_at``, so filtering on
  ``updated_at`` would never purge forgotten rows. ANY status purges:
  forgotten rows purge too.
* **Index purge FIRST, per row.** Each candidate row is purged from the
  derived RAGFlow semantic index via ``index.delete_memory(team, event_id)``
  — keyed by the recorded-memory event id, exactly like the forget verb —
  BEFORE the store row is deleted. A purge that raises or reports ``False``
  SKIPS the store delete and is counted as an index failure: the row stays
  for the NEXT run to retry (no permanent orphans, no index/store
  divergence) and is excluded from the rest of THIS run, so a persistently
  failing index can never spin the batch loop. Already-gone counts as
  success.
* **Bounded committing batches.** Each batch of at most
  :data:`DEFAULT_BATCH_SIZE` rows runs in its OWN transaction: an Engine
  bind commits per batch, so a huge backlog never holds one giant
  transaction open; a Connection bind (the test recipe) runs each batch in
  a SAVEPOINT inside the caller's transaction and rolls back with it.
* **The audit trail survives the purge.** Every hard-deleted row appends
  one ``memory_retention_purged`` event to the append-only
  ``investigation_events`` ledger — under the ROW'S OWN investigation_id,
  with a structure-only payload (``memory_id`` + ``event_id``) and the
  replay-safe idempotency key ``retention:<memory_id>``. The run ends with
  exactly one ``memory_retention_enforced`` summary event under a fresh
  per-run investigation id. The ledger rows for the purged memories (and
  every other event) are RETAINED by design — this module never deletes
  from the ledger. ``findings`` / ``sources`` / ``claim_provenance`` /
  ``ruled_out`` are OUT of scope.
* **Corpus documents purge in the same pass (2026-09-29 T2).** Team corpus
  uploads (``corpus_upload`` into the per-team RAGFlow dataset
  ``agent-memory::<tenant>``) outliving the SAME policy window are purged
  with the ordering M6 established for memory rows: enumerate the team
  dataset's documents, then per expired document RAGFlow REST delete FIRST,
  then one ``corpus_retention_purged`` audit event (tenant = team, payload
  ``{dataset_id, document_id, name, create_time}``, replay-safe idempotency
  key ``retention:<dataset_id>:<document_id>``). A failed delete skips only
  that document, is counted in the run summary, and is retried next run; the
  dataset itself always survives. **Age basis: RAGFlow document
  ``create_time``** — the wedge holds no corpus-document table, so RAGFlow's
  ingest timestamp is the only truthful age basis. Caveat recorded with the
  design: it is INGEST time, not source-document time. A document without a
  parseable ``create_time`` is never purged. A team WITHOUT a policy makes
  NO corpus enumeration call at all.
* **claim_content orphan sweep.** After each batch, unreferenced
  ``claim_content`` rows are deleted with the guard SQL reused VERBATIM from
  ``scripts/ci/smoke_live_stdio.py`` — the table has NO tenant column, so a
  row still referenced by ``claim_provenance`` or a surviving ``memories``
  row (from any tenant) is never touched, and only the content ids captured
  from the batch are candidates.
* **Closed authorization.** Setting a policy requires an OWNER membership,
  read on the same connection/transaction as the upsert. A non-owner
  member, an outsider, and an unknown team all collapse to the SAME closed
  ``NOT_FOUND`` envelope (design T2): team existence never leaks.
* **Idempotent.** Rerunning enforcement immediately purges 0 — the expired
  rows are gone, and the per-row audit events dedupe on their idempotency
  key. A team WITHOUT a policy is a pure no-op: nothing purged, nothing
  written to the ledger.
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

from . import teams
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

# Bounded per-transaction batch: one enforce run commits at most this many
# memory deletions per transaction, so a huge backlog never holds one giant
# transaction open. Callers may lower it; raising it is their risk.
DEFAULT_BATCH_SIZE = 200

# System actor recorded as the ledger user_id when enforce_team_retention is
# called without an operator (the CLI always passes --by).
_SYSTEM_ACTOR = "retention"

# claim_content has NO tenant column — the orphan sweep must therefore guard
# on references from ANY tenant. This SQL is reused verbatim from
# scripts/ci/smoke_live_stdio.py (the verified-live cleanup idiom): only the
# captured ids are candidates, and a row any surviving reference still points
# at is never touched.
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
    """Closed ``NOT_FOUND``: the team does not exist OR the actor is not an
    owner.

    The two are deliberately indistinguishable (design T2) — a non-member
    learns nothing about the team's existence. The message matches the
    resolver/mint-time closed envelope byte-for-byte.
    """

    code = MemoryErrorCode.NOT_FOUND


def _validate_team(team: str) -> str:
    if not team or not teams.TEAM_ID_RE.match(team):
        raise ValidationError(
            "team must look like 'team_' + 32 lowercase hex chars",
            details={"field": "team"},
        )
    return team


def _validate_days(days: Any) -> int:
    try:
        days_int = int(days)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            "days must be a positive integer",
            details={"field": "days"},
        ) from exc
    if days_int <= 0:
        raise ValidationError(
            "days must be a positive integer",
            details={"field": "days"},
        )
    return days_int


def get_team_retention(conn: sa.Connection, *, team: str, actor: str) -> dict[str, Any]:
    """Read the policy only after verifying current membership on the same connection."""
    from .teams import assert_membership

    assert_membership(conn, team=team, user_id=actor)
    return {"team": team, "retention_days": _fetch_policy(conn, team)}


def set_team_retention(
    conn: sa.Connection, *, team: str, days: Any, actor: str
) -> dict[str, Any]:
    """Insert or update the team's retention policy (owner-gated).

    ``actor`` must hold an OWNER membership for the team — the role is read
    on the SAME connection/transaction as the upsert (design §4.6: resolve-
    time data is never trusted), so a demote mid-request cannot slip in.
    A missing team, a non-owner membership, and no membership at all all
    raise the same closed :class:`TeamRetentionNotFound` (T2).

    Returns ``{team, retention_days, set_by}``.
    """
    _validate_team(team)
    days_int = _validate_days(days)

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
        raise TeamRetentionNotFound("no memory scope for this identity")

    # The 0008 CHECK (retention_days > 0) is the database backstop; the
    # trigger bumps updated_at on the UPDATE arm. set_by is stamped from the
    # gated actor — never from caller-supplied row data.
    row = conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.team_policies (tenant, retention_days, set_by)
            VALUES (:team, :days, :actor)
            ON CONFLICT (tenant) DO UPDATE
            SET retention_days = EXCLUDED.retention_days,
                set_by = EXCLUDED.set_by
            RETURNING tenant, retention_days, set_by
            """
        ),
        {"team": team, "days": days_int, "actor": actor},
    ).one()
    return {
        "team": str(row.tenant),
        "retention_days": int(row.retention_days),
        "set_by": row.set_by,
    }


@contextmanager
def _batch_scope(bind: sa.Engine | sa.Connection) -> Iterator[sa.Connection]:
    """One batch transaction.

    Engine bind (the live path): a real committing transaction per batch, so
    a bounded backlog never holds one giant transaction open. Connection
    bind (the test recipe): a SAVEPOINT inside the caller's transaction,
    rolled back with it (the repo ``_begin`` precedent) — the rolled-back
    fixture pattern stays residue-free.
    """
    if isinstance(bind, sa.Connection):
        with bind.begin_nested():
            yield bind
        return
    with bind.begin() as conn:
        yield conn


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


def _purge_corpus_document(index: Any, dataset_id: str, document_id: str) -> bool:
    """Purge one corpus document from RAGFlow FIRST; True only on success.

    Same contract as :func:`_purge_index_copy` — True on success or
    already-gone, exceptions swallowed to False so a failing delete skips
    only that document (retried next run) and never blocks the batch.
    """
    if index is None:
        return False
    try:
        return bool(index.delete_corpus_document(dataset_id, document_id))
    except Exception:
        return False


def enforce_team_retention(
    bind: sa.Engine | sa.Connection,
    index: Any,
    *,
    team: str,
    actor: str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Purge the team's memories AND corpus documents older than its window.

    No policy row → a pure no-op summary (nothing purged, nothing written
    to the ledger, NO corpus enumeration call). Otherwise, for each bounded
    batch of expired rows (``created_at < reference - retention_days``, ANY
    status — forgotten rows purge too): purge the index copy FIRST,
    hard-delete the store row, and append the per-row audit event; then
    sweep orphaned ``claim_content``. Then the corpus half: enumerate the
    team dataset's documents (RAGFlow is the only store of record for
    corpus uploads — the wedge keeps no corpus-document table), and per
    document whose RAGFlow ``create_time`` is older than the same cutoff:
    REST delete FIRST, then one ``corpus_retention_purged`` audit event.
    Finally append ONE summary event under a fresh per-run investigation id
    and return the summary dict:

    ``{team, actor, retention_days, purged, index_failures, batches,
    index_noop, corpus_purged, corpus_failures}`` — ``index_noop`` mirrors
    the forget verb's honest degradation: True when the injected index is
    missing or the no-op instance, in which case every memory candidate is
    skipped and counted as an index failure and the corpus half does not
    run at all (nothing is silently half-purged).

    ``reference_time`` is a deterministic-clock seam for live gates only
    (the CLI never passes it): the age comparison is executed for real
    against genuine RAGFlow ``create_time`` values, only the clock is
    injected. It never fakes timestamps in RAGFlow's own tables. A naive
    value is read as UTC.
    """
    _validate_team(team)
    if batch_size <= 0:
        raise ValidationError(
            "batch_size must be a positive integer",
            details={"field": "batch_size"},
        )

    if isinstance(bind, sa.Connection):
        policy_days = _fetch_policy(bind, team)
    else:
        with bind.connect() as conn:
            policy_days = _fetch_policy(conn, team)

    summary: dict[str, Any] = {
        "team": team,
        "actor": actor,
        "retention_days": policy_days,
        "purged": 0,
        "index_failures": 0,
        "batches": 0,
        "index_noop": index is None or bool(getattr(index, "is_noop", False)),
        "corpus_purged": 0,
        "corpus_failures": 0,
    }
    if policy_days is None:
        return summary

    if reference_time is not None and reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=UTC)
    reference = reference_time or datetime.now(UTC)
    cutoff = reference - timedelta(days=policy_days)
    cutoff_ts = cutoff.timestamp()
    # One fresh investigation id per RUN: the corpus purge events and the
    # summary event ride it together (corpus documents have no wedge-side
    # investigation of their own).
    run_investigation_id = str(uuid.uuid4())
    failed_ids: list[Any] = []  # rows whose index purge failed: retried NEXT run
    while True:
        with _batch_scope(bind) as conn:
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

    # --- Corpus half (2026-09-29 T2) ---------------------------------------
    # The dataset always survives; only aged documents go. Enumeration is
    # read-only (never creates an empty dataset as an enforce side effect)
    # and happens ONLY when a policy exists. A no-op/absent index skips the
    # half entirely — the index_noop flag above is the honest signal.
    if index is not None and not bool(getattr(index, "is_noop", False)):
        corpus = index.list_corpus_documents(team)
        if corpus:
            dataset_id = corpus["dataset_id"]
            with _batch_scope(bind) as conn:
                for doc in corpus["documents"]:
                    create_time = doc.get("create_time")
                    try:
                        aged = (
                            create_time is not None
                            and float(create_time) < cutoff_ts
                        )
                    except (TypeError, ValueError):
                        # An undated document can never be SHOWN older than
                        # the window — keep it, never purge blind.
                        logger.warning(
                            "enforce(%r): corpus document %r has unparseable "
                            "create_time %r — keeping it",
                            team,
                            doc.get("document_id"),
                            create_time,
                        )
                        aged = False
                    if not aged:
                        continue
                    document_id = doc["document_id"]
                    if not _purge_corpus_document(index, dataset_id, document_id):
                        # Skip-and-retry-next-run, counted; never blocks the batch.
                        summary["corpus_failures"] += 1
                        continue
                    _append_audit(
                        conn,
                        tenant=team,
                        user_id=actor or _SYSTEM_ACTOR,
                        investigation_id=run_investigation_id,
                        verb=VERB_CORPUS_PURGED,
                        payload={
                            "dataset_id": dataset_id,
                            "document_id": document_id,
                            "name": doc.get("name"),
                            "create_time": create_time,
                        },
                        idempotency_key=f"retention:{dataset_id}:{document_id}",
                    )
                    summary["corpus_purged"] += 1

    # ONE summary event per run, under the fresh per-run investigation id.
    # The user_id is the operator (the CLI's --by); a system run records the
    # self-describing sentinel.
    with _batch_scope(bind) as conn:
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
            },
            idempotency_key=None,
        )
    return summary


def _fetch_policy(conn: sa.Connection, team: str) -> int | None:
    row = conn.execute(
        text(
            f"""
            SELECT retention_days FROM {SCHEMA}.team_policies
            WHERE tenant = :team
            """
        ),
        {"team": team},
    ).first()
    return int(row[0]) if row is not None else None
