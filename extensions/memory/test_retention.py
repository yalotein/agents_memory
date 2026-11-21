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

import pytest
import sqlalchemy as sa

from extensions.memory import retention
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory._retention_test_support import (
    OWNER,
    _seed_memory,
    _seed_policy,
    _seed_team,
    _team_id,
)
from extensions.memory.errors import MemoryError, MemoryErrorCode

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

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
# Seed helpers live in _retention_test_support.py.
# --------------------------------------------------------------------------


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
