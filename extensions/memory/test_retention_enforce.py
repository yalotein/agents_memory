"""Tests for ``retention.enforce_team_retention`` (M6), split from ``test_retention.py``.

The contract (purge wiring, audit trail, orphan sweep, index-failure honesty,
idempotency, isolation) and the rolled-back isolation recipe are documented
in ``test_retention.py``; the stubs and helpers are imported from it; ``engine``/``conn`` come from conftest.py.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.memory import retention
from extensions.memory._repo_test_support import as_owner
from extensions.memory._retention_test_support import (
    OWNER,
    _seed_memory,
    _seed_policy,
    _seed_team,
    _team_id,
)
from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.test_retention import (
    ACTOR,
    MEMBER,
    PERSONAL,
    FlakyRetentionIndex,
    NoopRetentionIndex,
    StubRetentionIndex,
    _audit_rows,
    _memory_rows,
    requires_db,
)

# --------------------------------------------------------------------------
# enforce — purge wiring, index-first, batching.
# --------------------------------------------------------------------------


@requires_db
def test_enforce_purges_expired_memories_and_index_copies(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER, members=(MEMBER,))
    _seed_policy(conn, team=team, days=30)
    expired_a = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    # Forgotten rows purge too (any status).
    expired_b = _seed_memory(
        conn, tenant=team, user_id=MEMBER, age_days=60, status="forgotten"
    )
    fresh = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=1)
    index = StubRetentionIndex()

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary["team"] == team
    assert summary["actor"] == ACTOR
    assert summary["retention_days"] == 30
    assert summary["purged"] == 2
    assert summary["index_failures"] == 0
    assert summary["batches"] == 1
    assert summary["index_noop"] is False

    # Store: expired gone, fresh kept.
    remaining = {str(r.id) for r in _memory_rows(conn, tenant=team)}
    assert remaining == {fresh["memory_id"]}

    # Index: one delete_memory per expired row, keyed (team, record event_id).
    assert sorted(index.delete_calls, key=lambda c: c["event_id"]) == sorted(
        [
            {"tenant": team, "event_id": expired_a["event_id"]},
            {"tenant": team, "event_id": expired_b["event_id"]},
        ],
        key=lambda c: c["event_id"],
    )


@requires_db
def test_enforce_batches_are_bounded(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    for _ in range(5):
        _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    index = StubRetentionIndex()

    summary = retention.enforce_team_retention(
        conn, index, team=team, actor=ACTOR, batch_size=2, dry_run=False
    )

    assert summary["purged"] == 5
    assert summary["batches"] == 3  # 2 + 2 + 1
    assert summary["index_failures"] == 0
    assert len(index.delete_calls) == 5
    assert _memory_rows(conn, tenant=team) == []


# --------------------------------------------------------------------------
# enforce — audit trail (the ledger outlives the purge).
# --------------------------------------------------------------------------


@requires_db
def test_enforce_writes_exact_audit_rows_and_keeps_ledger(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER, members=(MEMBER,))
    _seed_policy(conn, team=team, days=30)
    expired_a = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    expired_b = _seed_memory(conn, tenant=team, user_id=MEMBER, age_days=90)
    index = StubRetentionIndex()

    retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    purged = _audit_rows(conn, tenant=team, verb="memory_retention_purged")
    assert len(purged) == 2
    by_memory = {}
    for row in purged:
        assert row.user_id in {OWNER, MEMBER}  # audited under the row's author
        assert row.payload == {
            "memory_id": row.payload["memory_id"],
            "event_id": row.payload["event_id"],
        }
        by_memory[row.payload["memory_id"]] = row
    for seeded in (expired_a, expired_b):
        row = by_memory[seeded["memory_id"]]
        # Under the ROW'S OWN investigation id, replay-safe idempotency key.
        assert row.investigation_id == seeded["investigation_id"]
        assert row.idempotency_key == f"retention:{seeded['memory_id']}"
        assert row.payload["event_id"] == seeded["event_id"]

    # Exactly one summary event, under a fresh per-run investigation id.
    summaries = _audit_rows(conn, tenant=team, verb="memory_retention_enforced")
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.user_id == ACTOR
    assert summary.investigation_id not in {
        expired_a["investigation_id"],
        expired_b["investigation_id"],
    }
    assert summary.payload == {
        "purged": 2,
        "index_failures": 0,
        "batches": 1,
        "actor": ACTOR,
        "corpus_purged": 0,
        "corpus_failures": 0,
        "memories": 2,
        "documents": 0,
        "annotations_purged": 0,
    }
    assert summary.idempotency_key is None

    # The recorded-memory ledger rows REMAIN: the audit trail outlives the
    # purge by design (plus the 2 purge events + 1 summary = 5 total).
    recorded = _audit_rows(conn, tenant=team, verb="memory_recorded")
    assert {r.investigation_id for r in recorded} == {
        expired_a["investigation_id"],
        expired_b["investigation_id"],
    }
    with as_owner(conn):
        total = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM agents_memory.investigation_events "
                "WHERE tenant = :tenant"
            ),
            {"tenant": team},
        ).scalar_one()
    assert total == 5


# --------------------------------------------------------------------------
# enforce — claim_content orphan sweep (guard SQL verbatim from the smoke).
# --------------------------------------------------------------------------


@requires_db
def test_enforce_sweeps_only_unreferenced_claim_content(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    # Memory A: its content row becomes an orphan once the memory is purged.
    memory_a = _seed_memory(
        conn, tenant=team, user_id=OWNER, age_days=90, content="orphan candidate"
    )
    # Memory B: its content row is ALSO referenced by a claim_provenance row,
    # so the sweep must keep it.
    memory_b = _seed_memory(
        conn, tenant=team, user_id=OWNER, age_days=90, content="still quoted"
    )
    prov_event_id = uuid.uuid4()
    prov_investigation_id = uuid.uuid4()
    with as_owner(conn):
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.investigation_events
                    (id, investigation_id, tenant, user_id, verb, event_version, payload)
                VALUES (:event_id, :investigation_id, :tenant, :user_id,
                        'claim_provenance_recorded', 1, '{}'::jsonb)
                """
            ),
            {
                "event_id": str(prov_event_id),
                "investigation_id": str(prov_investigation_id),
                "tenant": team,
                "user_id": OWNER,
            },
        )
        source_id = conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.sources
                    (investigation_id, tenant, user_id, event_id, source_ref)
                VALUES (:investigation_id, :tenant, :user_id, :event_id, 'SRC-1')
                RETURNING id
                """
            ),
            {
                "investigation_id": str(prov_investigation_id),
                "tenant": team,
                "user_id": OWNER,
                "event_id": str(prov_event_id),
            },
        ).scalar_one()
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.claim_provenance
                    (investigation_id, tenant, user_id, event_id, claim,
                     source_id, content_id)
                VALUES (:investigation_id, :tenant, :user_id, :event_id,
                        'the claim', :source_id, :content_id)
                """
            ),
            {
                "investigation_id": str(prov_investigation_id),
                "tenant": team,
                "user_id": OWNER,
                "event_id": str(prov_event_id),
                "source_id": str(source_id),
                "content_id": memory_b["content_id"],
            },
        )
    index = StubRetentionIndex()

    retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    # Memory A's content is gone (orphan); memory B's survives (referenced);
    # both memories themselves are purged.
    assert _memory_rows(conn, tenant=team) == []
    with as_owner(conn):
        assert (
            conn.execute(
                sa.text(
                    "SELECT 1 FROM agents_memory.claim_content WHERE id = :id"
                ),
                {"id": memory_a["content_id"]},
            ).first()
            is None
        )
        assert (
            conn.execute(
                sa.text(
                    "SELECT 1 FROM agents_memory.claim_content WHERE id = :id"
                ),
                {"id": memory_b["content_id"]},
            ).first()
            is not None
        )


# --------------------------------------------------------------------------
# enforce — index failure: store row kept, retried next run.
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize("raise_instead", [False, True], ids=["false", "raise"])
def test_enforce_index_failure_keeps_row_and_next_run_retries(
    conn: sa.Connection, raise_instead: bool
) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    ok = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    failing = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    flaky = FlakyRetentionIndex({failing["event_id"]}, raise_instead=raise_instead)

    first = retention.enforce_team_retention(conn, flaky, team=team, actor=ACTOR, dry_run=False)
    assert first["purged"] == 1
    assert first["index_failures"] == 1
    # The failed row KEEPS its store row (no permanent orphans) and gets no
    # purge audit row; the successful one is gone with its audit row.
    remaining = {str(r.id) for r in _memory_rows(conn, tenant=team)}
    assert remaining == {failing["memory_id"]}
    purged = _audit_rows(conn, tenant=team, verb="memory_retention_purged")
    assert [r.payload["memory_id"] for r in purged] == [ok["memory_id"]]
    assert {c["event_id"] for c in flaky.delete_calls} == {
        ok["event_id"],
        failing["event_id"],
    }

    # Next run retries with a healthy index: the survivor purges cleanly.
    healthy = StubRetentionIndex()
    second = retention.enforce_team_retention(conn, healthy, team=team, actor=ACTOR, dry_run=False)
    assert second["purged"] == 1
    assert second["index_failures"] == 0
    assert _memory_rows(conn, tenant=team) == []
    assert healthy.delete_calls == [
        {"tenant": team, "event_id": failing["event_id"]}
    ]
    purged = _audit_rows(conn, tenant=team, verb="memory_retention_purged")
    assert {r.payload["memory_id"] for r in purged} == {
        ok["memory_id"],
        failing["memory_id"],
    }


@requires_db
def test_enforce_noop_index_counts_every_row_as_index_failure(
    conn: sa.Connection,
) -> None:
    """Honest degradation: an unconfigured index (is_noop) must not fake a
    purge — every row is skipped and counted, nothing is deleted."""
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    seeded = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    index = NoopRetentionIndex()

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary["purged"] == 0
    assert summary["index_failures"] == 1
    assert summary["index_noop"] is True
    assert [str(r.id) for r in _memory_rows(conn, tenant=team)] == [
        seeded["memory_id"]
    ]
    assert _audit_rows(conn, tenant=team, verb="memory_retention_purged") == []


# --------------------------------------------------------------------------
# enforce — idempotency + no-policy no-op.
# --------------------------------------------------------------------------


@requires_db
def test_enforce_immediate_rerun_purges_zero(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    index = StubRetentionIndex()

    first = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert first["purged"] == 1

    calls_after_first = len(index.delete_calls)
    second = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert second["purged"] == 0
    assert second["index_failures"] == 0
    assert second["batches"] == 0
    # Nothing left to purge: the index is not even consulted again.
    assert len(index.delete_calls) == calls_after_first

    # No duplicate per-row audit events (idempotency key is replay-safe) and
    # exactly one summary event per RUN.
    assert len(_audit_rows(conn, tenant=team, verb="memory_retention_purged")) == 1
    assert (
        len(_audit_rows(conn, tenant=team, verb="memory_retention_enforced")) == 2
    )


@requires_db
def test_enforce_without_policy_is_pure_noop(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    seeded = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=900)
    index = StubRetentionIndex()

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary == {
        "team": team,
        "actor": ACTOR,
        "dry_run": False,
        "cutoff": None,
        "retention_days": None,
        "document_retention_days": None,
        "datasets": 0,
        "memories": 0,
        "documents": 0,
        "annotations_purged": 0,
        "failures": 0,
        "purged": 0,
        "index_failures": 0,
        "batches": 0,
        "index_noop": False,
        "corpus_purged": 0,
        "corpus_failures": 0,
        "archived": False,
        "rows_purged": 0,
        "datasets_deleted": 0,
    }
    assert index.delete_calls == []
    assert [str(r.id) for r in _memory_rows(conn, tenant=team)] == [
        seeded["memory_id"]
    ]
    # Nothing written to the ledger at all.
    with as_owner(conn):
        assert (
            conn.execute(
                sa.text(
                    "SELECT COUNT(*) FROM agents_memory.investigation_events "
                    "WHERE tenant = :tenant"
                ),
                {"tenant": team},
            ).scalar_one()
            == 1  # only the seeded memory_recorded row
        )


# --------------------------------------------------------------------------
# enforce — isolation: personal + other-team memories untouched.
# --------------------------------------------------------------------------


@requires_db
def test_enforce_leaves_personal_and_other_team_memories_untouched(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    other_team = _team_id()
    _seed_team(conn, team=team, owner=OWNER, members=(MEMBER,))
    _seed_team(conn, team=other_team, owner=OWNER)
    _seed_policy(conn, team=team, days=30)
    team_memory = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    # The member's PERSONAL tenant rows (tenant == user == sub) are old too.
    personal = _seed_memory(
        conn, tenant=PERSONAL, user_id=PERSONAL, age_days=900
    )
    # Another team with no policy (and an old row) is out of scope entirely.
    other = _seed_memory(conn, tenant=other_team, user_id=OWNER, age_days=900)
    index = StubRetentionIndex()

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary["purged"] == 1
    assert _memory_rows(conn, tenant=team) == []
    assert [r.id for r in _memory_rows(conn, tenant=PERSONAL)] == [
        personal["memory_id"]
    ]
    assert [r.id for r in _memory_rows(conn, tenant=other_team)] == [
        other["memory_id"]
    ]
    assert index.delete_calls == [
        {"tenant": team, "event_id": team_memory["event_id"]}
    ]


@requires_db
def test_enforce_rejects_non_team_tenant(conn: sa.Connection) -> None:
    index = StubRetentionIndex()

    with pytest.raises(MemoryError) as excinfo:
        retention.enforce_team_retention(conn, index, team=PERSONAL, actor=ACTOR, dry_run=False)

    assert excinfo.value.detail.code == MemoryErrorCode.VALIDATION_ERROR
    assert excinfo.value.detail.details.get("field") == "team"
    assert index.delete_calls == []
