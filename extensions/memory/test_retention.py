"""Tests for the per-team retention policy module (M6).

``extensions.memory.retention`` owns the 0008 ``team_policies`` table access
and the enforce loop that hard-deletes expired team memories. These tests pin
the locked contract:

  * **owner-gated set** — only a team OWNER can set the policy; a non-owner
    member, an outsider, and an unknown team all collapse to the SAME closed
    ``NOT_FOUND`` envelope (design T2: team existence never leaks);
  * **enforce** — expired memories (``created_at < now() - retention_days``,
    ANY status: forgotten rows purge too) are hard-deleted from the store AND
    purged from the derived RAGFlow index FIRST, one
    ``delete_memory(team, event_id)`` per row under the recorded-memory
    event id;
  * **audit** — each purged row appends one ``memory_retention_purged``
    ledger event under the ROW'S OWN investigation_id with a structure-only
    payload (``memory_id`` + ``event_id``) and the replay-safe idempotency
    key ``retention:<memory_id>``; the run ends with exactly one
    ``memory_retention_enforced`` summary event under a fresh
    investigation_id. The recorded-memory ledger rows (and every other
    investigation_events row) REMAIN — the audit trail survives the purge;
  * **orphan sweep** — after each batch, unreferenced ``claim_content`` rows
    are deleted with the verbatim smoke-script guard (the table has no
    tenant column; a content row still referenced by ``claim_provenance``
    or a surviving ``memories`` row is never touched);
  * **index failure honesty** — a row whose index purge raises or returns
    False KEEPS its store row (no permanent orphans: the next run retries
    it) and is counted as an index failure; already-gone counts as success;
  * **idempotency** — an immediate rerun purges 0 and writes no duplicate
    per-row audit events;
  * **isolation** — a missing policy is a pure no-op; personal memories and
    OTHER teams' memories are never touched; non-team tenants are rejected.

Isolation contract (same recipe as ``test_repo.py`` / ``test_server.py``):
every DB test runs inside ONE outer transaction that is rolled back in
teardown, so the live store is never mutated. ``enforce_team_retention``
accepts that connection directly: each batch runs in a SAVEPOINT
(``begin_nested``) inside the caller's transaction — the repo ``_begin``
precedent — while the live path passes an Engine and gets one committing
transaction per batch.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from extensions.memory import retention
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import MemoryError, MemoryErrorCode

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

OWNER = "u_ret_owner"
MEMBER = "u_ret_member"
ACTOR = "u_ret_operator"
PERSONAL = "u_ret_personal"  # self-consistent personal identity


# --------------------------------------------------------------------------
# Duck-typed index stubs (same idiom as test_server_forget_purge.py).
# --------------------------------------------------------------------------


class StubRetentionIndex:
    """Recording stand-in for the RagflowIndex delete seam (is_noop=False)."""

    is_noop = False

    def __init__(self, *, delete_result: bool = True) -> None:
        self.delete_result = delete_result
        self.delete_calls: list[dict] = []

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        self.delete_calls.append({"tenant": tenant, "event_id": event_id})
        return self.delete_result

    def list_corpus_documents(self, tenant: str, **_kw) -> dict:
        return {"dataset_id": "ds_stub", "documents": [], "complete": True}

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        return True


class FlakyRetentionIndex:
    """Stand-in whose delete fails (False or raise) for a chosen event set."""

    is_noop = False

    def __init__(
        self, fail_events: set[str], *, raise_instead: bool = False
    ) -> None:
        self.fail_events = set(fail_events)
        self.raise_instead = raise_instead
        self.delete_calls: list[dict] = []

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        self.delete_calls.append({"tenant": tenant, "event_id": event_id})
        if event_id in self.fail_events:
            if self.raise_instead:
                raise RuntimeError("RAGFlow is down")
            return False
        return True

    def list_corpus_documents(self, tenant: str, **_kw) -> dict:
        return {"dataset_id": "ds_stub", "documents": [], "complete": True}

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        return True


class NoopRetentionIndex:
    """Stand-in for the unconfigured (no RAGFLOW_API_KEY) index — honest False."""

    is_noop = True

    def __init__(self) -> None:
        self.delete_calls: list[dict] = []

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        self.delete_calls.append({"tenant": tenant, "event_id": event_id})
        return False


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as test_server.py / test_repo.py).
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


# --------------------------------------------------------------------------
# Seed helpers.
# --------------------------------------------------------------------------


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _seed_team(
    conn: sa.Connection, *, team: str, owner: str = OWNER, members: tuple[str, ...] = ()
) -> None:
    """One team row plus an owner membership (and optional plain members)."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, 'retention test team', :owner)
            """
        ),
        {"tenant": team, "owner": owner},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:tenant, :owner, 'owner', :owner)
            """
        ),
        {"tenant": team, "owner": owner},
    )
    for member in members:
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memberships
                    (tenant, user_id, role, created_by)
                VALUES (:tenant, :user_id, 'member', :owner)
                """
            ),
            {"tenant": team, "user_id": member, "owner": owner},
        )


def _seed_policy(conn: sa.Connection, *, team: str, days: int = 30) -> None:
    """Insert a policy row directly (set_team_retention has its own tests)."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_policies (tenant, retention_days, set_by)
            VALUES (:tenant, :days, :owner)
            """
        ),
        {"tenant": team, "days": days, "owner": OWNER},
    )


def _seed_memory(
    conn: sa.Connection,
    *,
    tenant: str,
    user_id: str,
    age_days: int = 90,
    status: str = "active",
    content: str | None = None,
    namespace: str = "default",
    thread_id: str = "retention-thread",
) -> dict:
    """One recorded-memory row pair (ledger event + projection).

    Returns the ids the assertions key on. ``age_days`` sets created_at
    explicitly — ``forget`` bumps ``updated_at``, so retention MUST key on
    ``created_at`` and these seeds pin that.
    """
    memory_id = uuid.uuid4()
    event_id = uuid.uuid4()
    investigation_id = uuid.uuid4()
    created = datetime.now(UTC) - timedelta(days=age_days)
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version, payload)
            VALUES (:event_id, :investigation_id, :tenant, :user_id,
                    'memory_recorded', 1, '{}'::jsonb)
            """
        ),
        {
            "event_id": str(event_id),
            "investigation_id": str(investigation_id),
            "tenant": tenant,
            "user_id": user_id,
        },
    )
    content_id = None
    if content is not None:
        content_id = conn.execute(
            sa.text(
                "INSERT INTO agents_memory.claim_content (content) "
                "VALUES (:content) RETURNING id"
            ),
            {"content": content},
        ).scalar_one()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memories
                (id, tenant, user_id, investigation_id, namespace, thread_id,
                 kind, content, tags, event_id, status, content_id,
                 created_at, updated_at)
            VALUES
                (:memory_id, :tenant, :user_id, :investigation_id, :namespace,
                 :thread_id, 'note', :content, '{}'::jsonb, :event_id, :status,
                 :content_id, :created, :created)
            """
        ),
        {
            "memory_id": str(memory_id),
            "tenant": tenant,
            "user_id": user_id,
            "investigation_id": str(investigation_id),
            "namespace": namespace,
            "thread_id": thread_id,
            "content": content,
            "event_id": str(event_id),
            "status": status,
            "content_id": str(content_id) if content_id else None,
            "created": created,
        },
    )
    return {
        "memory_id": str(memory_id),
        "event_id": str(event_id),
        "investigation_id": str(investigation_id),
        "content_id": str(content_id) if content_id else None,
        "created_at": created,
    }


def _memory_rows(conn: sa.Connection, *, tenant: str) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            "SELECT id::text AS id, status, created_at FROM agents_memory.memories "
            "WHERE tenant = :tenant ORDER BY created_at, id"
        ),
        {"tenant": tenant},
    ).all()


def _audit_rows(conn: sa.Connection, *, tenant: str, verb: str) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            """
            SELECT investigation_id::text AS investigation_id, user_id, verb,
                   payload, idempotency_key
            FROM agents_memory.investigation_events
            WHERE tenant = :tenant AND verb = :verb
            ORDER BY created_at, id
            """
        ),
        {"tenant": tenant, "verb": verb},
    ).all()


# --------------------------------------------------------------------------
# set_team_retention — owner gate (T2 closed) + upsert.
# --------------------------------------------------------------------------


@requires_db
def test_set_team_retention_owner_inserts_and_upserts(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    second_owner = "u_ret_second_owner"
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships
                (tenant, user_id, role, created_by)
            VALUES (:tenant, :user_id, 'owner', :owner)
            """
        ),
        {"tenant": team, "user_id": second_owner, "owner": OWNER},
    )

    first = retention.set_team_retention(conn, team=team, days=30, actor=OWNER)
    assert first == {"team": team, "retention_days": 30,
                     "document_retention_days": None, "set_by": OWNER}

    second = retention.set_team_retention(conn, team=team, days=7, actor=second_owner)
    assert second == {"team": team, "retention_days": 7,
                      "document_retention_days": None, "set_by": second_owner}

    row = conn.execute(
        sa.text(
            """
            SELECT retention_days, set_by
            FROM agents_memory.team_policies WHERE tenant = :t
            """
        ),
        {"t": team},
    ).one()
    assert row.retention_days == 7  # upsert, not a second row
    assert row.set_by == second_owner


@requires_db
def test_set_team_retention_update_bumps_updated_at(conn: sa.Connection) -> None:
    """The 0008 trigger (reusing 0002 set_updated_at()) fires on the upsert's
    UPDATE arm.

    The trigger stamps now() — transaction-constant — so within ONE rolled-
    back transaction a self-set row cannot show a bump; the backdate is
    seeded with a direct INSERT (no INSERT trigger), and the set call's
    UPDATE arm must move it forward.
    """
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_policies
                (tenant, retention_days, set_by, updated_at)
            VALUES (:tenant, 30, :owner, now() - interval '10 days')
            """
        ),
        {"tenant": team, "owner": OWNER},
    )
    stale = conn.execute(
        sa.text(
            "SELECT updated_at FROM agents_memory.team_policies WHERE tenant = :t"
        ),
        {"t": team},
    ).scalar_one()

    retention.set_team_retention(conn, team=team, days=45, actor=OWNER)

    row = conn.execute(
        sa.text(
            """
            SELECT retention_days, set_by, updated_at
            FROM agents_memory.team_policies WHERE tenant = :t
            """
        ),
        {"t": team},
    ).one()
    assert row.retention_days == 45
    assert row.set_by == OWNER
    assert row.updated_at > stale


@requires_db
def test_set_team_retention_non_owner_member_is_closed_not_found(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER, members=(MEMBER,))

    with pytest.raises(MemoryError) as excinfo:
        retention.set_team_retention(conn, team=team, days=30, actor=MEMBER)

    assert excinfo.value.detail.code == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


@requires_db
def test_set_team_retention_outsider_and_unknown_team_same_closed_envelope(
    conn: sa.Connection,
) -> None:
    """T2: member-vs-outsider-vs-unknown produce byte-identical failures."""
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER, members=(MEMBER,))
    unknown = _team_id()

    envelopes = []
    for actor, target in [
        (MEMBER, team),  # plain member, not an owner
        ("u_ret_outsider", team),  # no membership at all
        (OWNER, unknown),  # owner of nothing — the team does not exist
        ("u_ret_outsider", unknown),  # total outsider
    ]:
        with pytest.raises(MemoryError) as excinfo:
            retention.set_team_retention(conn, team=target, days=30, actor=actor)
        detail = excinfo.value.detail
        envelopes.append(
            (detail.code, detail.message, detail.details, type(excinfo.value))
        )

    assert len({e[0] for e in envelopes}) == 1  # one code ...
    assert len({e[1] for e in envelopes}) == 1  # ... one message ...
    assert len({str(e[2]) for e in envelopes}) == 1  # ... one details dict ...
    assert len({e[3] for e in envelopes}) == 1  # ... one exception type
    assert envelopes[0][0] == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE
    # And nothing leaked into the policy table.
    assert (
        conn.execute(
            sa.text(
                "SELECT 1 FROM agents_memory.team_policies WHERE tenant = :t"
            ),
            {"t": team},
        ).first()
        is None
    )


@requires_db
@pytest.mark.parametrize("bad_days", [None, 0, -5, "abc"])
def test_set_team_retention_validates_days(
    conn: sa.Connection, bad_days: object
) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner=OWNER)

    with pytest.raises(MemoryError) as excinfo:
        retention.set_team_retention(conn, team=team, days=bad_days, actor=OWNER)

    assert excinfo.value.detail.code == MemoryErrorCode.VALIDATION_ERROR
    assert excinfo.value.detail.details.get("field") == "days"


@requires_db
def test_set_team_retention_rejects_non_team_tenant(conn: sa.Connection) -> None:
    with pytest.raises(MemoryError) as excinfo:
        retention.set_team_retention(conn, team=PERSONAL, days=30, actor=PERSONAL)

    assert excinfo.value.detail.code == MemoryErrorCode.VALIDATION_ERROR
    assert excinfo.value.detail.details.get("field") == "team"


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


# --------------------------------------------------------------------------
# P3-7: dry run by default, documents opt-in, document window setter.
# --------------------------------------------------------------------------

_RETENTION_VERBS = ("memory_retention_purged", "memory_retention_enforced", "corpus_retention_purged")


def _retention_ledger(conn: sa.Connection, team: str) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            "SELECT verb FROM agents_memory.investigation_events "
            "WHERE tenant = :t AND verb = ANY(:v)"
        ),
        {"t": team, "v": list(_RETENTION_VERBS)},
    ).all()


@requires_db
def test_default_is_dry_run_no_writes(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team, days=30)
    _seed_memory(conn, tenant=team, user_id=OWNER, age_days=90)
    index = NoopRetentionIndex()

    s = retention.enforce_team_retention(conn, index, team=team, actor=OWNER)

    assert s["dry_run"] is True and s["memories"] == 1 and s["purged"] == 0
    assert s["cutoff"] is not None
    assert index.delete_calls == []
    assert len(_memory_rows(conn, tenant=team)) == 1
    assert _retention_ledger(conn, team) == []


@requires_db
def test_pre_0013_policy_keeps_documents(conn: sa.Connection) -> None:
    from extensions.memory.test_retention_corpus import CorpusStubIndex, _doc, _expired_epoch

    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team, days=30)  # the 0008-era INSERT: no document column
    index = CorpusStubIndex(documents=[_doc("d-old", name="a", create_time=_expired_epoch())])

    s = retention.enforce_team_retention(conn, index, team=team, actor=OWNER, dry_run=False)

    assert s["documents"] == 0 and s["corpus_purged"] == 0
    assert s["document_retention_days"] is None
    assert index.delete_calls == []


@requires_db
def test_set_document_days(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    out = retention.set_team_retention(conn, team=team, days=30, actor=OWNER, document_days=90)
    assert out["document_retention_days"] == 90
    got = retention.get_team_retention(conn, team=team, actor=OWNER)
    assert got["document_retention_days"] == 90
    with pytest.raises(MemoryError):
        retention.set_team_retention(conn, team=team, days=30, actor=OWNER, document_days=0)
