"""Isolated tests for the agents_memory repository (T3).

Isolation contract (verified recipe): every DB test runs inside ONE outer
transaction on a single connection that is **rolled back** in teardown, so the
live ``agents_memory`` schema is never mutated. The repo is built with
``MemoryRepo.bound(connection)`` so all its writes/reads run in SAVEPOINTs on
that same connection.

Critical gates exercised here:
  * cross-tenant isolation — user B cannot read user A (CRITICAL)
  * idempotency replay — same key twice = one row, no error
  * DSN-down — unreachable store raises a structured MemoryStoreUnavailable
  * recall returns the COMPRESSION shape, not a raw timeline dump
"""

from __future__ import annotations

import logging
import threading
import time
import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import Identity
from extensions.memory import repo as repo_module
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import (
    InvestigationNotFound,
    MemoryErrorCode,
    MemoryStoreUnavailable,
    ValidationError,
)
from extensions.memory.repo import MemoryRepo, Recall, Scope
from extensions.memory.scopes import scope_for

# Skip the whole module cleanly if the runtime DSN is not configured, rather
# than erroring — keeps the suite green on machines without secrets.env.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)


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
    """A connection wrapped in an outer transaction that is rolled back.

    Nothing this test writes is ever committed to the live schema.
    """
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)


def _scope(tenant: str = "t_test", user: str = "u_a", namespace: str = "investigation", thread_id: str | None = None) -> Scope:
    return Scope(
        tenant=tenant,
        user_id=user,
        namespace=namespace,
        thread_id=thread_id or str(uuid.uuid4()),
    )


# --------------------------------------------------------------------------
# Scope validation (no DB needed)
# --------------------------------------------------------------------------


def test_scope_rejects_empty_dimensions():
    for kwargs in (
        {"tenant": "", "user_id": "u", "namespace": "investigation", "thread_id": str(uuid.uuid4())},
        {"tenant": "t", "user_id": "  ", "namespace": "investigation", "thread_id": str(uuid.uuid4())},
        {"tenant": "t", "user_id": "u", "namespace": "investigation", "thread_id": ""},
    ):
        with pytest.raises(ValidationError):
            Scope(**kwargs)


# --------------------------------------------------------------------------
# Happy path + recall compression
# --------------------------------------------------------------------------


@requires_db
def test_recall_returns_compression_shape_not_timeline(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope, title="FTO on widget X")
    repo.record_finding(scope, summary="Prior art A anticipates claim 1", status="decided")
    repo.record_finding(scope, summary="Need to check claim 4 against ref B", status="open")
    repo.record_ruled_out(scope, direction="design-around via material swap", reason="cost")
    repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US1234567B2",
        stance="contradict",
        locator={"page": 4, "figure": "2"},
        quote="A widget comprising a flange...",
    )

    result = repo.recall(scope)

    # COMPRESSION object, exactly the four keys + investigation_id — NOT events.
    assert isinstance(result, Recall)
    d = result.to_dict()
    assert set(d.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
    }
    # No raw timeline / event list leaked into the shape.
    assert "events" not in d
    assert "timeline" not in d

    # Decided vs open are separated (compression, not a dump). Decided also
    # carries the ruled-out door (settled = closed conclusions + closed doors).
    assert any("Prior art A anticipates claim 1" in s for s in d["decided"])
    assert any("Need to check claim 4 against ref B" in s for s in d["what_matters_now"])
    assert any("Ruled out" in s for s in d["decided"])
    assert all("Prior art A anticipates claim 1" not in s for s in d["still_open"])

    # CRITICAL de-alias gate: what_matters_now (ranked priorities) and still_open
    # (evidence gaps) must NOT be the same list — that was the relabel bug.
    assert d["what_matters_now"] != d["still_open"]

    # The open finding has no supporting provenance -> it surfaces as a GAP.
    assert any("Need to check claim 4 against ref B" in s for s in d["still_open"])
    assert any("no provenance" in s.lower() for s in d["still_open"])

    # `why` is a real rationale grounded in citations (source + quote + stance),
    # NOT a count tally like "N provenance link(s)".
    assert "provenance link" not in d["why"]
    # The contended/cited conclusion carries its actual source ref and stance.
    assert "US1234567B2" in d["why"]
    assert "contradict" in d["why"]


@requires_db
def test_provenance_for_returns_quote_and_locator(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(
        scope,
        claim="the flange is anticipated",
        source_ref="US7654321B1",
        source_version="B1",
        stance="support",
        locator={"page": 12, "table": 3},
        patent_claim_no="1",
        confidence=0.9,
        jurisdiction="US",
        quote="...wherein the flange extends radially...",
    )
    rows = repo.provenance_for(scope, "the flange is anticipated")
    assert len(rows) == 1
    row = rows[0]
    assert row["stance"] == "support"
    assert row["source_ref"] == "US7654321B1"
    assert row["locator"] == {"page": 12, "table": 3}
    assert row["quote"] == "...wherein the flange extends radially..."
    assert row["redacted"] is False
    assert row["confidence"] == 0.9


# --------------------------------------------------------------------------
# CRITICAL: cross-tenant + cross-user isolation
# --------------------------------------------------------------------------


@requires_db
def test_cross_user_isolation_recall_is_not_found(repo: MemoryRepo):
    """User B must NOT be able to recall user A's investigation."""
    inv = str(uuid.uuid4())
    a = Scope(tenant="t_test", user_id="u_a", namespace="investigation", thread_id=inv)
    # Same tenant + same investigation_id, different user.
    b = Scope(tenant="t_test", user_id="u_b", namespace="investigation", thread_id=inv)

    repo.start_investigation(a, title="A's secret FTO")
    repo.record_finding(a, summary="A's confidential conclusion", status="decided")
    repo.record_claim_provenance(
        a, claim="A's claim", source_ref="US1", stance="support", quote="A's quote"
    )

    # A can read its own.
    assert repo.recall(a).decided == ["A's confidential conclusion"]

    # B (different user, same investigation_id) gets ownership-404, never A's data.
    with pytest.raises(InvestigationNotFound):
        repo.recall(b)
    with pytest.raises(InvestigationNotFound):
        repo.provenance_for(b, "A's claim")
    with pytest.raises(InvestigationNotFound):
        repo.what_have_we_ruled_out(b)


@requires_db
def test_cross_tenant_isolation_recall_is_not_found(repo: MemoryRepo):
    """Tenant Y must NOT be able to recall tenant X's investigation."""
    inv = str(uuid.uuid4())
    x = Scope(tenant="tenant_x", user_id="u", namespace="investigation", thread_id=inv)
    y = Scope(tenant="tenant_y", user_id="u", namespace="investigation", thread_id=inv)

    repo.start_investigation(x)
    repo.record_finding(x, summary="X tenant finding", status="open")

    # X sees its own open finding (it surfaces as a gap — no provenance yet).
    assert any("X tenant finding" in s for s in repo.recall(x).still_open)
    with pytest.raises(InvestigationNotFound):
        repo.recall(y)


@requires_db
def test_provenance_for_does_not_leak_other_scopes_claim(repo: MemoryRepo):
    """Same claim text under two users stays partitioned by scope."""
    inv = str(uuid.uuid4())
    a = Scope(tenant="t_test", user_id="u_a", namespace="investigation", thread_id=inv)
    b = Scope(tenant="t_test", user_id="u_b", namespace="investigation", thread_id=inv)
    repo.start_investigation(a)
    repo.start_investigation(b)
    repo.record_claim_provenance(
        a, claim="shared claim text", source_ref="A_SRC", stance="support", quote="A quote"
    )
    repo.record_claim_provenance(
        b, claim="shared claim text", source_ref="B_SRC", stance="contradict", quote="B quote"
    )
    a_rows = repo.provenance_for(a, "shared claim text")
    b_rows = repo.provenance_for(b, "shared claim text")
    assert [r["source_ref"] for r in a_rows] == ["A_SRC"]
    assert [r["source_ref"] for r in b_rows] == ["B_SRC"]
    assert a_rows[0]["quote"] == "A quote"
    assert b_rows[0]["quote"] == "B quote"


# --------------------------------------------------------------------------
# Citation-quote redaction (redact_claim_content)
# --------------------------------------------------------------------------


@requires_db
def test_redact_claim_content_hides_quote_in_provenance_for_and_why(repo: MemoryRepo):
    """Redaction must be honored by every read path: quote gone, link intact."""
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_finding(scope, summary="claim 1 is anticipated", status="decided")
    res = repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US1234567B2",
        stance="contradict",
        quote="the exact sensitive quote",
    )
    pid = res["provenance_id"]
    assert repo.provenance_for(scope, "claim 1 is anticipated")[0]["quote"] == (
        "the exact sensitive quote"
    )

    out = repo.redact_claim_content(scope, provenance_id=pid)
    assert out["redacted"] is True

    row = repo.provenance_for(scope, "claim 1 is anticipated")[0]
    assert row["quote"] is None
    assert row["redacted"] is True
    # The structural citation survives: claim -> source link, locator, stance.
    assert row["source_ref"] == "US1234567B2"
    assert row["stance"] == "contradict"
    # recall's `why` no longer carries the quote text either.
    assert "the exact sensitive quote" not in repo.recall(scope).why


@requires_db
def test_redact_claim_content_is_idempotent(repo: MemoryRepo, conn: sa.Connection):
    """Re-redact is a no-op success that appends no second event."""
    scope = _scope()
    repo.start_investigation(scope)
    pid = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q"
    )["provenance_id"]

    assert repo.redact_claim_content(scope, provenance_id=pid)["redacted"] is True
    assert repo.redact_claim_content(scope, provenance_id=pid)["redacted"] is True

    n = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.investigation_events
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
              AND verb = 'claim_content_redacted'
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n == 1


@requires_db
def test_redact_claim_content_cross_user_is_not_found(repo: MemoryRepo):
    """User B redacting user A's provenance collapses to NOT_FOUND — no leak,
    and A's quote stays readable."""
    inv = str(uuid.uuid4())
    a = Scope(tenant="t_test", user_id="u_a", namespace="investigation", thread_id=inv)
    b = Scope(tenant="t_test", user_id="u_b", namespace="investigation", thread_id=inv)
    repo.start_investigation(a)
    pid = repo.record_claim_provenance(
        a, claim="A claim", source_ref="A_SRC", stance="support", quote="A secret quote"
    )["provenance_id"]

    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(b, provenance_id=pid)

    assert repo.provenance_for(a, "A claim")[0]["quote"] == "A secret quote"


@requires_db
def test_redact_claim_content_rejects_bad_uuid(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.redact_claim_content(scope, provenance_id="not-a-uuid")


@requires_db
def test_redact_claim_content_without_quote_is_not_found(repo: MemoryRepo):
    """A provenance row recorded with no quote has nothing to redact."""
    scope = _scope()
    repo.start_investigation(scope)
    pid = repo.record_claim_provenance(scope, claim="c", stance="uncertain")[
        "provenance_id"
    ]
    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope, provenance_id=pid)


@requires_db
def test_record_memory_replay_does_not_orphan_claim_content(
    repo: MemoryRepo, conn: sa.Connection
):
    """Replay must not insert an orphan duplicate claim_content row (PII).

    The memories projection is idempotent on (event_id), but the claim_content
    INSERT used to run on every call — a replay wrote a second content row that
    nothing referenced and no forget could reach.
    """
    scope = _scope(namespace="default")
    key = "idem-replay-content"
    repo.record_memory(scope, "sensitive preference", idempotency_key=key)
    repo.record_memory(scope, "sensitive preference", idempotency_key=key)

    n = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.claim_content WHERE content = 'sensitive preference'")
    ).scalar_one()
    assert n == 1


# --------------------------------------------------------------------------
# Time-window filtering (since/until, half-open [since, until)) + cross-scope
# --------------------------------------------------------------------------

# Window boundary fixtures. Semantics: created_at >= since AND created_at <
# until (since inclusive, until exclusive). All times UTC.
_T0 = "2026-09-20T12:00:00+00:00"  # before the window
_T1 = "2026-09-21T00:00:00+00:00"  # == since (INCLUDED)
_T2 = "2026-09-22T00:00:00+00:00"  # == until (EXCLUDED)
_T3 = "2026-09-23T12:00:00+00:00"  # after the window


def _insert_memory_at(
    conn: sa.Connection,
    scope: Scope,
    *,
    content: str,
    created_at: str,
    namespace: str | None = None,
    thread_id: str | None = None,
) -> None:
    """Direct-insert one memories row at an exact created_at.

    ``record_memory`` stamps transaction-time ``now()``, which every call in
    one test txn shares — exact boundary tests need controlled timestamps, so
    we insert the parent event row + projection row directly.
    """
    ns = namespace if namespace is not None else scope.namespace
    tid = thread_id if thread_id is not None else scope.thread_id
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version,
                 payload, created_at)
            VALUES
                (:eid, :g, :t, :u, 'memory_recorded', 1, '{}'::jsonb, :ts)
            """
        ),
        {"eid": event_id, "g": scope.event_group_id(), "t": scope.tenant,
         "u": scope.user_id, "ts": created_at},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memories
                (tenant, user_id, investigation_id, namespace, thread_id,
                 kind, content, event_id, status, created_at)
            VALUES
                (:t, :u, :g, :ns, :tid, 'note', :c, :eid, 'active', :ts)
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "g": scope.event_group_id(),
         "ns": ns, "tid": tid, "c": content, "eid": event_id, "ts": created_at},
    )


def _insert_finding_at(
    conn: sa.Connection,
    scope: Scope,
    *,
    summary: str,
    status: str,
    created_at: str,
) -> None:
    """Direct-insert one findings row at an exact created_at (see _insert_memory_at)."""
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version,
                 payload, created_at)
            VALUES
                (:eid, :g, :t, :u, 'finding_recorded', 1, '{}'::jsonb, :ts)
            """
        ),
        {"eid": event_id, "g": scope.event_group_id(), "t": scope.tenant,
         "u": scope.user_id, "ts": created_at},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.findings
                (investigation_id, tenant, user_id, event_id, summary, status,
                 created_at)
            VALUES
                (:g, :t, :u, :eid, :s, :st, :ts)
            """
        ),
        {"g": scope.event_group_id(), "t": scope.tenant, "u": scope.user_id,
         "eid": event_id, "s": summary, "st": status, "ts": created_at},
    )


@requires_db
def test_recall_memories_window_boundaries(repo: MemoryRepo, conn: sa.Connection):
    """Half-open window [since, until): row AT since is in, row AT until is out."""
    scope = _scope(namespace="work")
    for content, ts in (("m0", _T0), ("m1", _T1), ("m2", _T2), ("m3", _T3)):
        _insert_memory_at(conn, scope, content=content, created_at=ts)

    contents = lambda **kw: {
        m["content"] for m in repo.recall_memories(scope, **kw)
    }
    assert contents(since="2026-09-21") == {"m1", "m2", "m3"}
    assert contents(until="2026-09-22") == {"m0", "m1"}
    assert contents(since="2026-09-21", until="2026-09-22") == {"m1"}
    # No window -> everything (default unchanged).
    assert contents() == {"m0", "m1", "m2", "m3"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"since": "not-a-date"},
        {"until": "2026-02-30"},  # invalid calendar date
        {"since": "2026-09-22", "until": "2026-09-21"},  # reversed window
    ],
    ids=["bad-since", "bad-until", "reversed"],
)
@requires_db
def test_recall_memories_window_rejects_bad_bounds(repo: MemoryRepo, kwargs):
    scope = _scope(namespace="work")
    with pytest.raises(ValidationError):
        repo.recall_memories(scope, **kwargs)


@requires_db
def test_recall_memories_cross_scope_unions_namespaces(repo: MemoryRepo, conn: sa.Connection):
    """cross_scope=True unions all of the caller's namespaces/threads."""
    base = {"tenant": "t_test", "user_id": "u_a"}
    _insert_memory_at(conn, Scope(**base, namespace="default", thread_id="t1"),
                      content="personal", created_at=_T1)
    _insert_memory_at(conn, Scope(**base, namespace="agent", thread_id="s1"),
                      content="episode", created_at=_T1)
    _insert_memory_at(conn, Scope(**base, namespace="project-x", thread_id="p1"),
                      content="project", created_at=_T1)

    exact = Scope(**base, namespace="default", thread_id="t1")
    assert [m["content"] for m in repo.recall_memories(exact)] == ["personal"]
    union = {m["content"] for m in repo.recall_memories(exact, cross_scope=True)}
    assert union == {"personal", "episode", "project"}


@requires_db
def test_recall_memories_cross_scope_still_isolates_users(
    repo: MemoryRepo, conn: sa.Connection
):
    """Cross-scope unions namespaces but NEVER crosses (tenant, user)."""
    a = {"tenant": "t_test", "user_id": "u_a"}
    _insert_memory_at(conn, Scope(**a, namespace="default", thread_id="t1"),
                      content="A personal", created_at=_T1)
    _insert_memory_at(conn, Scope(**a, namespace="agent", thread_id="s1"),
                      content="A episode", created_at=_T1)
    b_scope = Scope(tenant="t_test", user_id="u_b", namespace="default", thread_id="t1")

    assert repo.recall_memories(b_scope, cross_scope=True) == []


@requires_db
def test_recall_investigation_since_window_filters_compression_inputs(
    repo: MemoryRepo, conn: sa.Connection
):
    """Weekly-delta: recall(since=...) compresses only in-window activity."""
    scope = _scope()
    repo.start_investigation(scope)
    _insert_finding_at(conn, scope, summary="old settled finding",
                       status="decided", created_at=_T0)
    _insert_finding_at(conn, scope, summary="new settled finding",
                       status="decided", created_at=_T3)

    both = repo.recall(scope)
    assert any("old settled finding" in s for s in both.decided)

    delta = repo.recall(scope, since="2026-09-21")
    assert any("new settled finding" in s for s in delta.decided)
    assert not any("old settled finding" in s for s in delta.decided)


@requires_db
def test_list_investigations_since_window(repo: MemoryRepo, conn: sa.Connection):
    inv_old, inv_new = str(uuid.uuid4()), str(uuid.uuid4())
    for inv, ts in ((inv_old, _T0), (inv_new, _T3)):
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.investigation_events
                    (investigation_id, tenant, user_id, verb, event_version,
                     payload, created_at)
                VALUES (:g, 't_test', 'u_a', 'investigation_started', 1,
                        '{}'::jsonb, :ts)
                """
            ),
            {"g": inv, "ts": ts},
        )

    listing = Scope(tenant="t_test", user_id="u_a", namespace="default", thread_id="listing")
    all_ids = {r["id"] for r in repo.list_investigations(listing)}
    assert all_ids == {inv_old, inv_new}
    windowed = {
        r["id"]
        for r in repo.list_investigations(listing, since="2026-09-21")
    }
    assert windowed == {inv_new}


@requires_db
def test_list_investigations_namespace_filter(repo: MemoryRepo):
    """The optional namespace filter de-noises the listing: investigation
    groups surface via their ``investigation_started`` event; memory event
    groups declare their namespace in the ``memory_recorded`` payload."""
    inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(tenant="t_test", user_id="u_a", namespace="investigation", thread_id=inv),
        title="FTO widget X",
    )
    repo.record_memory(
        Scope(tenant="t_test", user_id="u_a", namespace="default", thread_id="thread-1"),
        content="always use pytest",
        kind="preference",
    )

    listing = Scope(tenant="t_test", user_id="u_a", namespace="default", thread_id="listing")

    everything = {r["id"] for r in repo.list_investigations(listing)}
    assert inv in everything
    memory_groups = everything - {inv}
    assert memory_groups, "the memory event group must be listed without a filter"

    investigations = repo.list_investigations(listing, namespace="investigation")
    assert [r["id"] for r in investigations] == [inv]

    memories = repo.list_investigations(listing, namespace="default")
    assert [r["id"] for r in memories] == sorted(memory_groups)
    assert all(r["title"] is None for r in memories)

    unknown = repo.list_investigations(listing, namespace="no-such-namespace")
    assert unknown == []


@requires_db
def test_list_investigations_blank_namespace_is_validation_error(repo: MemoryRepo):
    listing = Scope(tenant="t_test", user_id="u_a", namespace="default", thread_id="listing")
    with pytest.raises(ValidationError):
        repo.list_investigations(listing, namespace="   ")


@requires_db
def test_list_memories_window(repo: MemoryRepo, conn: sa.Connection):
    base = {"tenant": "t_test", "user_id": "u_a"}
    scope = Scope(**base, namespace="default", thread_id="t1")
    _insert_memory_at(conn, scope, content="old", created_at=_T0)
    _insert_memory_at(conn, scope, content="new", created_at=_T1)

    full = repo.list_memories(scope)
    assert [(s["namespace"], s["thread_id"], s["memory_count"]) for s in full] == [
        ("default", "t1", 2)
    ]
    windowed = repo.list_memories(scope, since="2026-09-21")
    assert [(s["namespace"], s["thread_id"], s["memory_count"]) for s in windowed] == [
        ("default", "t1", 1)
    ]


@requires_db
def test_provenance_for_includes_created_at(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q"
    )
    rows = repo.provenance_for(scope, "c")
    assert len(rows) == 1
    assert rows[0]["created_at"] and "T" in rows[0]["created_at"]


# --------------------------------------------------------------------------
# Idempotency replay
# --------------------------------------------------------------------------


@requires_db
def test_idempotent_finding_replay_is_noop(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope)
    key = "idem-finding-1"
    r1 = repo.record_finding(scope, summary="dedup me", idempotency_key=key)
    r2 = repo.record_finding(scope, summary="dedup me", idempotency_key=key)
    # Same event id returned, not a duplicate.
    assert r1["event_id"] == r2["event_id"]

    n_events = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.investigation_events
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
              AND idempotency_key = :k
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id, "k": key},
    ).scalar_one()
    assert n_events == 1

    n_findings = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.findings
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n_findings == 1


@requires_db
def test_idempotent_provenance_replay_is_noop(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope)
    key = "idem-prov-1"
    r1 = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q", idempotency_key=key
    )
    r2 = repo.record_claim_provenance(
        scope, claim="c", source_ref="S", stance="support", quote="q", idempotency_key=key
    )
    assert r1["event_id"] == r2["event_id"]
    assert r1.get("provenance_id") == r2.get("provenance_id")

    n = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.claim_provenance
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n == 1
    # And exactly one PII content row, not two.
    n_content = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.claim_content WHERE content = 'q'")
    ).scalar_one()
    assert n_content == 1


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


@requires_db
def test_bad_stance_rejected(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_claim_provenance(scope, claim="c", stance="maybe")


@requires_db
def test_empty_finding_rejected(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="   ")


@requires_db
def test_bad_finding_status_rejected(repo: MemoryRepo):
    """A typo'd status (decieded) must raise ValidationError, not mis-file silently."""
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="typo status", status="decieded")


@requires_db
@pytest.mark.parametrize("status", ["open", "decided", "closed", "resolved"])
def test_recognized_finding_statuses_accepted(repo: MemoryRepo, status: str):
    """Exactly the statuses recall recognizes (open + decided|closed|resolved) are valid."""
    scope = _scope()
    repo.start_investigation(scope)
    res = repo.record_finding(scope, summary=f"finding {status}", status=status)
    assert res["status"] == status


@requires_db
def test_typo_finding_status_never_reaches_db(repo: MemoryRepo, conn: sa.Connection):
    """The rejected write must leave no event and no findings row behind."""
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError):
        repo.record_finding(scope, summary="should not persist", status="decieded")

    n_events = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.investigation_events
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n_events == 1  # only the investigation_started event

    n_findings = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM agents_memory.findings
            WHERE tenant = :t AND user_id = :u AND investigation_id = :i
            """
        ),
        {"t": scope.tenant, "u": scope.user_id, "i": scope.investigation_id},
    ).scalar_one()
    assert n_findings == 0


# --------------------------------------------------------------------------
# DSN-down -> structured error (never silent)
# --------------------------------------------------------------------------


def test_dsn_unreachable_raises_structured_error():
    """A repo pointed at a dead host raises MemoryStoreUnavailable, not silence."""
    # 127.0.0.1:1 is a closed port -> connection refused on connect.
    dead = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"
    repo = MemoryRepo.from_url(dead, connect_timeout=2)
    scope = _scope()
    try:
        with pytest.raises(MemoryStoreUnavailable) as exc_info:
            repo.start_investigation(scope)
        # Structured: carries the closed-envelope code, not an empty result.
        err = exc_info.value
        assert err.detail.code is MemoryErrorCode.MEMORY_STORE_UNAVAILABLE
        assert err.to_envelope()["error"]["code"] == "MEMORY_STORE_UNAVAILABLE"
    finally:
        repo.dispose()


def test_dsn_unreachable_on_read_path_too():
    dead = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"
    repo = MemoryRepo.from_url(dead, connect_timeout=2)
    try:
        with pytest.raises(MemoryStoreUnavailable):
            repo.recall(_scope())
    finally:
        repo.dispose()


# --------------------------------------------------------------------------
# SELECTION LAYER — pure, deterministic, NO DB. The live quality win.
# --------------------------------------------------------------------------

from extensions.memory.recall import (
    Citation,
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    SalientSlice,
    heuristic_narrative,
    load_llm_config,
    narrate,
    select_salient,
)

INV = "inv-1"


def _select(findings=(), ruled_out=(), provenance=(), top_n=7) -> SalientSlice:
    return select_salient(
        investigation_id=INV,
        findings=list(findings),
        ruled_out=list(ruled_out),
        provenance=list(provenance),
        top_n=top_n,
    )


def test_select_what_matters_now_is_not_still_open():
    """The de-alias bug fix: the two axes are computed differently."""
    s = _select(
        findings=[
            FindingRow("open A with support", "open", seq=0),
            FindingRow("open B no evidence", "open", seq=1),
        ],
        provenance=[ProvenanceRow(claim="open A with support", stance="support", seq=0)],
    )
    # what_matters_now ranks BOTH open findings; still_open only the gap (B).
    assert any("open A" in x for x in s.what_matters_now)
    assert any("open B" in x for x in s.what_matters_now)
    assert s.what_matters_now != s.still_open
    assert any("open B" in x for x in s.still_open)
    assert all("open A" not in x for x in s.still_open)


def test_select_ranks_contended_findings_first():
    """A contradicted finding outranks an uncontended, lower-risk one."""
    s = _select(
        findings=[
            FindingRow("calm uncontested finding", "open", seq=10),  # newer
            FindingRow("hotly contested finding", "open", seq=0),  # older
        ],
        provenance=[
            ProvenanceRow(claim="hotly contested finding", stance="support", seq=0),
            ProvenanceRow(claim="hotly contested finding", stance="contradict", seq=1),
        ],
    )
    # Despite being older, the contended finding ranks first.
    assert "contested" in s.what_matters_now[0]
    assert "[contested]" in s.what_matters_now[0]


def test_select_high_risk_outranks_low_risk_when_both_uncontended():
    s = _select(
        findings=[
            FindingRow("low risk thing", "open", detail={"risk": "low"}, seq=5),
            FindingRow("high risk thing", "open", detail={"risk": "high"}, seq=0),
        ],
    )
    assert "high risk thing" in s.what_matters_now[0]
    assert "high risk" in s.what_matters_now[0]


def test_select_decided_includes_settled_and_ruled_out_with_reason():
    s = _select(
        findings=[FindingRow("a settled conclusion", "decided", seq=0)],
        ruled_out=[RuledOutRow(direction="magnetic coupling", reason="fails torque spec")],
    )
    assert "a settled conclusion" in s.decided
    door = [x for x in s.decided if "magnetic coupling" in x]
    assert door, "ruled-out direction must appear in decided"
    assert "fails torque spec" in door[0], "ruled-out reason must be carried"


def test_select_still_open_distinguishes_no_evidence_from_uncertain():
    s = _select(
        findings=[
            FindingRow("finding with zero provenance", "open", seq=0),
            FindingRow("finding with uncertain only", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(claim="finding with uncertain only", stance="uncertain", seq=0)
        ],
    )
    gaps = "\n".join(s.still_open)
    assert "finding with zero provenance" in gaps and "no provenance recorded" in gaps
    assert "finding with uncertain only" in gaps and "uncertain" in gaps


def test_select_truncates_with_plus_k_rollup():
    findings = [FindingRow(f"open finding number {i}", "open", seq=i) for i in range(10)]
    s = _select(findings=findings, top_n=7)
    # 7 findings + 1 rollup line.
    assert s.overflow == 3
    assert any(x.startswith("(+3 more") for x in s.what_matters_now)
    # The ranked list itself (excluding rollup) is capped at top_n.
    real = [x for x in s.what_matters_now if not x.startswith("(+")]
    assert len(real) == 7


def test_select_why_carries_real_citations_not_counts():
    s = _select(
        findings=[FindingRow("claim X holds", "open", seq=0)],
        provenance=[
            ProvenanceRow(
                claim="claim X holds",
                stance="contradict",
                source_ref="US999",
                quote="the device lacks the flange",
                confidence=0.8,
                seq=0,
            )
        ],
    )
    assert s.why_items, "why must carry citation items for contended findings"
    conclusion, cites = s.why_items[0]
    assert conclusion == "claim X holds"
    assert cites[0].source_ref == "US999"
    assert cites[0].stance == "contradict"
    assert cites[0].quote == "the device lacks the flange"
    # And the rendered heuristic 'why' is rationale, not a tally.
    why = heuristic_narrative(s)["why"]
    assert "US999" in why and "the device lacks the flange" in why
    assert "provenance link" not in why


def test_select_empty_axes_reported_explicitly():
    s = _select(findings=[FindingRow("only open finding", "open", seq=0)])
    # No decided findings, no ruled-out -> decided is empty and flagged.
    assert "decided" in s.empty_axes
    narrated = heuristic_narrative(s)
    assert narrated["decided"] == ["Nothing settled yet."]


def test_select_is_deterministic():
    args = {
        "findings": [
            FindingRow("f1", "open", detail={"risk": "high"}, seq=0),
            FindingRow("f2", "decided", seq=1),
        ],
        "provenance": [ProvenanceRow(claim="f1", stance="contradict", source_ref="S", seq=0)],
        "ruled_out": [RuledOutRow("dir", "why")],
    }
    a = _select(**args).to_debug_dict()
    b = _select(**args).to_debug_dict()
    assert a == b


# --------------------------------------------------------------------------
# CITATION ATTACHMENT — a claim must land on ONE finding, not every near-dup.
# (regression guard for the over-attach / over-contested-tag weakness)
# --------------------------------------------------------------------------


def _contested_count(slice_) -> int:
    return sum(1 for x in slice_.what_matters_now if "[contested]" in x)


def _quote_occurrences(slice_, quote: str) -> int:
    return sum(
        1
        for (_concl, cites) in slice_.why_items
        for c in cites
        if c.quote == quote
    )


def test_near_duplicate_findings_do_not_over_attach_quote():
    """A single contradicting claim attaches to the closest finding only.

    F1 is an exact match for the claim; F2 is a near-duplicate (claim is a
    substring of F2). The old boolean relate-test attached the quote to BOTH and
    flagged BOTH contested. Now: exactly one citation, exactly one contested tag.
    """
    s = _select(
        findings=[
            FindingRow("compound inhibits kinase activity", "open", seq=0),
            FindingRow("compound inhibits kinase activity strongly in vitro", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(
                claim="compound inhibits kinase activity",
                stance="contradict",
                source_ref="US123",
                quote="no measurable inhibition observed",
                seq=0,
            )
        ],
    )
    # Quote surfaces exactly once across all why_items — not duplicated.
    assert _quote_occurrences(s, "no measurable inhibition observed") == 1
    # Exactly one finding is flagged contested, not both near-duplicates.
    assert _contested_count(s) == 1
    # The exact-match finding (F1) is the one that owns the contested tag.
    contested = next(x for x in s.what_matters_now if "[contested]" in x)
    assert "compound inhibits kinase activity" in contested
    assert "strongly in vitro" not in contested


def test_near_duplicate_tie_breaks_to_lowest_seq_deterministically():
    """Two identical-summary findings tie on score → the earliest (seq) wins."""
    s = _select(
        findings=[
            FindingRow("the alpha pathway is blocked", "open", seq=0),
            FindingRow("the alpha pathway is blocked", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(
                claim="the alpha pathway is blocked",
                stance="contradict",
                source_ref="EP9",
                quote="pathway remained active",
                seq=0,
            )
        ],
    )
    assert _quote_occurrences(s, "pathway remained active") == 1
    assert _contested_count(s) == 1
    # Determinism: re-running yields an identical slice.
    again = _select(
        findings=[
            FindingRow("the alpha pathway is blocked", "open", seq=0),
            FindingRow("the alpha pathway is blocked", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(
                claim="the alpha pathway is blocked",
                stance="contradict",
                source_ref="EP9",
                quote="pathway remained active",
                seq=0,
            )
        ],
    )
    assert s.to_debug_dict() == again.to_debug_dict()


def test_distinct_findings_each_keep_their_own_citation():
    """The fix must not starve genuinely distinct findings of their evidence."""
    s = _select(
        findings=[
            FindingRow("formulation increases bioavailability", "open", seq=0),
            FindingRow("polymorph affects dissolution rate", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(
                claim="formulation increases bioavailability",
                stance="contradict",
                source_ref="S-A",
                quote="bioavailability unchanged",
                seq=0,
            ),
            ProvenanceRow(
                claim="polymorph affects dissolution rate",
                stance="contradict",
                source_ref="S-B",
                quote="dissolution rate identical",
                seq=1,
            ),
        ],
    )
    # Both distinct findings are contested and each carries its OWN quote once.
    assert _contested_count(s) == 2
    assert _quote_occurrences(s, "bioavailability unchanged") == 1
    assert _quote_occurrences(s, "dissolution rate identical") == 1
    # No cross-attachment: each why_item cites only its matching source.
    by_concl = {concl: cites for (concl, cites) in s.why_items}
    assert {c.source_ref for c in by_concl["formulation increases bioavailability"]} == {"S-A"}
    assert {c.source_ref for c in by_concl["polymorph affects dissolution rate"]} == {"S-B"}


# --------------------------------------------------------------------------
# NARRATIVE LAYER — LLM path (mocked) + deterministic fallback.
# --------------------------------------------------------------------------


def test_narrate_llm_path_receives_selected_slice_and_holds_envelope():
    """An injected client gets the SELECTED slice; the four-axis shape holds."""
    s = _select(
        findings=[FindingRow("priority finding", "open", detail={"risk": "high"}, seq=0)],
        provenance=[
            ProvenanceRow(claim="priority finding", stance="contradict", source_ref="S1", seq=0)
        ],
    )
    captured: dict = {}

    def fake_client(payload: dict) -> dict:
        captured.update(payload)
        return {
            "what_matters_now": ["LLM: act on the priority finding"],
            "decided": ["LLM: nothing settled"],
            "still_open": ["LLM: gaps remain"],
            "why": "LLM rationale grounded in S1",
        }

    out = narrate(s, client=fake_client)

    # The mock was handed the SELECTED slice (not raw rows): same axes/contents.
    assert captured["investigation_id"] == INV
    assert captured["what_matters_now"] == s.what_matters_now
    assert captured["still_open"] == s.still_open
    assert any(item["conclusion"] == "priority finding" for item in captured["why_items"])

    # Envelope shape is exactly the four axes + investigation_id.
    assert set(out.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
    }
    assert out["what_matters_now"] == ["LLM: act on the priority finding"]
    assert out["why"] == "LLM rationale grounded in S1"


def test_narrate_falls_back_when_client_raises():
    """If the LLM call errors, recall still returns the deterministic narrative."""
    s = _select(
        findings=[FindingRow("finding", "open", seq=0)],
        provenance=[ProvenanceRow(claim="finding", stance="support", source_ref="SRC", seq=0)],
    )

    def boom(_payload: dict) -> dict:
        raise RuntimeError("model timeout")

    out = narrate(s, client=boom)
    fallback = heuristic_narrative(s)
    assert out == fallback  # stable deterministic fallback
    assert set(out.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
    }


def test_narrate_no_key_uses_heuristic_fallback():
    """With no usable key (the live posture here), the heuristic narrative runs."""
    s = _select(
        findings=[FindingRow("open thing", "open", seq=0)],
        ruled_out=[RuledOutRow("dead end", "no basis")],
    )
    # Force an env with placeholder/empty creds -> not usable.
    cfg = load_llm_config({"OPENAI_API_KEY": "your-openai-key", "OPENAI_BASE_URL": ""})
    assert cfg.usable is False
    out = narrate(s, config=cfg)
    assert out == heuristic_narrative(s)
    assert any("dead end" in x for x in out["decided"])


def test_load_llm_config_rejects_placeholder_key():
    assert load_llm_config({"OPENAI_API_KEY": "your-openai-key-here"}).usable is False
    assert load_llm_config({}).usable is False
    real = load_llm_config(
        {"OPENAI_API_KEY": "sk-real-abc123", "OPENAI_BASE_URL": "https://gw.example/v1"}
    )
    assert real.usable is True
    assert real.model  # default model is set


# --------------------------------------------------------------------------
# UUID handling — bad investigation_id is VALIDATION_ERROR, never INTERNAL.
# --------------------------------------------------------------------------


def test_scope_rejects_non_uuid_investigation_id():
    with pytest.raises(ValidationError):
        Scope(tenant="t", user_id="u", namespace="investigation", thread_id="not-a-uuid")


def test_scope_accepts_valid_uuid():
    inv = str(uuid.uuid4())
    s = Scope(tenant="t", user_id="u", namespace="investigation", thread_id=inv)
    assert s.investigation_id == inv


def test_citation_to_dict_shape():
    c = Citation(source_ref="S", stance="support", quote="q", confidence=0.5)
    assert c.to_dict() == {
        "source_ref": "S",
        "stance": "support",
        "quote": "q",
        "confidence": 0.5,
    }


# --------------------------------------------------------------------------
# General memory verbs (remember / recall / forget)
# --------------------------------------------------------------------------


def test_scope_generalization_non_investigation_rejects_investigation_id():
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="my-thread")
    assert s.namespace == "default"
    assert s.thread_id == "my-thread"
    with pytest.raises(ValidationError):
        _ = s.investigation_id


def test_scope_event_group_id_is_stable_and_valid_uuid_for_non_investigation():
    s1 = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    s2 = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s1.event_group_id() == s2.event_group_id()
    # The event-log grouping id is a UUID even though thread_id is arbitrary.
    uuid.UUID(s1.event_group_id())
    assert s1.event_group_id() != s1.thread_id


# --------------------------------------------------------------------------
# Shared team scopes (M1, design §4.5) — the uuid5 event-group formula.
# --------------------------------------------------------------------------


def test_scope_shared_defaults_to_false():
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s.shared is False


def test_scope_event_group_id_personal_formula_is_byte_identical():
    # shared=False keeps the legacy uuid5 input verbatim — every existing
    # personal event group survives the M1 change untouched.
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s.event_group_id() == str(
        uuid.uuid5(uuid.NAMESPACE_DNS, "t:u:default:thread-1")
    )


def test_scope_event_group_id_shared_drops_user_id():
    s = Scope(
        tenant="team_x", user_id="member_a", namespace="default",
        thread_id="thread-1", shared=True,
    )
    assert s.event_group_id() == str(
        uuid.uuid5(uuid.NAMESPACE_DNS, "team_x:default:thread-1")
    )


def test_scope_event_group_id_shared_unites_team_members_in_one_group():
    # Two members of one team writing one logical team thread must land in a
    # SINGLE event-log group (design §4.5: without this, list_investigations
    # would show two permanent groups for one thread).
    member_a = Scope(
        tenant="team_x", user_id="member_a", namespace="default",
        thread_id="thread-1", shared=True,
    )
    member_b = Scope(
        tenant="team_x", user_id="member_b", namespace="default",
        thread_id="thread-1", shared=True,
    )
    assert member_a.event_group_id() == member_b.event_group_id()
    # The personal formula would have split them per author.
    personal = Scope(
        tenant="team_x", user_id="member_a", namespace="default", thread_id="thread-1"
    )
    assert personal.event_group_id() != member_a.event_group_id()


def test_scope_event_group_id_investigation_namespace_ignores_shared_flag():
    # Investigations group by the literal UUID either way — shared only
    # changes the uuid5 formula for non-investigation namespaces.
    inv = str(uuid.uuid4())
    personal = Scope(tenant="team_x", user_id="member_a", thread_id=inv)
    shared = Scope(tenant="team_x", user_id="member_b", thread_id=inv, shared=True)
    assert personal.event_group_id() == shared.event_group_id() == inv


# --------------------------------------------------------------------------
# scope_for — the one shared builder (design §4.4). Pure: no DB.
# --------------------------------------------------------------------------


def test_scope_for_personal_identity_is_not_shared():
    identity = Identity(tenant="user_a", user="user_a")
    s = scope_for(identity, "default", "thread-1")
    assert (s.tenant, s.user_id, s.namespace, s.thread_id) == (
        "user_a", "user_a", "default", "thread-1",
    )
    assert s.shared is False


def test_scope_for_team_identity_sets_shared():
    identity = Identity(tenant="team_x", user="user_a")
    s = scope_for(identity, "default", "thread-1")
    assert (s.tenant, s.user_id) == ("team_x", "user_a")
    assert s.shared is True
    # Two members of the same team thread -> one shared event group.
    other = scope_for(Identity(tenant="team_x", user="user_b"), "default", "thread-1")
    assert s.event_group_id() == other.event_group_id()


@requires_db
def test_record_memory_creates_event_and_projection(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope, content="always use pytest", kind="preference")

    assert result["kind"] == "preference"
    assert result["namespace"] == "default"
    assert result["thread_id"] == "thread-1"
    assert "memory_id" in result
    assert "event_id" in result


@requires_db
def test_recall_memories_scoped_to_thread(repo: MemoryRepo):
    scope_a = _scope(namespace="default", thread_id="thread-a")
    scope_b = _scope(namespace="default", thread_id="thread-b")

    repo.record_memory(scope_a, content="pytest", kind="preference")
    repo.record_memory(scope_b, content="unittest", kind="preference")

    hits = repo.recall_memories(scope_a)
    assert len(hits) == 1
    assert hits[0]["content"] == "pytest"


@requires_db
def test_recall_memories_kind_filter(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    repo.record_memory(scope, content="pytest", kind="preference")
    repo.record_memory(scope, content="service runs on :8009", kind="fact")

    prefs = repo.recall_memories(scope, kind="preference")
    assert len(prefs) == 1
    assert prefs[0]["kind"] == "preference"


@requires_db
def test_forget_memory_redacts_content(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope, content="sensitive note", kind="note")
    memory_id = result["memory_id"]

    repo.forget_memory(scope, memory_id)

    hits = repo.recall_memories(scope)
    assert len(hits) == 0

    # The row still exists but is forgotten and content is gone.
    summaries = repo.list_memories(scope)
    assert any(s["namespace"] == "default" and s["thread_id"] == "thread-1" for s in summaries)


@requires_db
def test_forget_memory_cross_tenant_not_found(repo: MemoryRepo):
    scope_a = _scope(tenant="tenant-a", namespace="default", thread_id="thread-1")
    scope_b = _scope(tenant="tenant-b", namespace="default", thread_id="thread-1")
    result = repo.record_memory(scope_a, content="secret", kind="note")

    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])


@requires_db
def test_forget_memory_wrong_namespace_thread_not_found(repo: MemoryRepo):
    scope_a = _scope(namespace="default", thread_id="thread-1")
    scope_b = _scope(namespace="other", thread_id="thread-1")
    result = repo.record_memory(scope_a, content="secret", kind="note")

    # Knowing the memory_id is not enough; namespace/thread_id must match too.
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])


@requires_db
def test_record_memory_idempotent(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    r1 = repo.record_memory(
        scope, content="pytest", kind="preference", idempotency_key="key-1"
    )
    r2 = repo.record_memory(
        scope, content="pytest", kind="preference", idempotency_key="key-1"
    )
    assert r1["memory_id"] == r2["memory_id"]
    assert r1["event_id"] == r2["event_id"]


@requires_db
def test_list_memories_returns_namespace_thread_summaries(repo: MemoryRepo):
    scope1 = _scope(namespace="default", thread_id="thread-1")
    scope2 = _scope(namespace="project-x", thread_id="thread-2")
    repo.record_memory(scope1, content="a", kind="note")
    repo.record_memory(scope2, content="b", kind="note")

    summaries = repo.list_memories(scope1)
    keys = {(s["namespace"], s["thread_id"]) for s in summaries}
    assert ("default", "thread-1") in keys
    assert ("project-x", "thread-2") in keys


# --------------------------------------------------------------------------
# Shared team scopes (M2, design §4.4-§4.6) — read relaxation + owner override.
#
# Isolation matrix: fixtures A, B are members of team T (shared scopes); A',
# B' are their personal scopes. A's team writes must be visible to B's
# shared-scope reads on EVERY relaxed path; personal rows never cross into
# team scope (or between teams); forget/redact stay author-only unless the
# caller's in-transaction membership role is 'owner'.
# --------------------------------------------------------------------------

VERB_FORGET_OWNER_OVERRIDE = "memory_forgotten_owner_override"
VERB_REDACT_OWNER_OVERRIDE = "claim_content_redacted_owner_override"


def _seed_team(conn: sa.Connection, members: dict[str, str]) -> str:
    """Insert one teams row plus one memberships row per member.

    ``members`` maps user_id -> role ('owner' | 'member'). Returns the team
    tenant id (fresh uuid4 per call, so tests never collide).
    """
    team = f"team_{uuid.uuid4().hex}"
    creator = next(iter(members))
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, :display_name, :created_by)
            """
        ),
        {"tenant": team, "display_name": "stream-f test team", "created_by": creator},
    )
    for user_id, role in members.items():
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memberships
                    (tenant, user_id, role, created_by)
                VALUES (:tenant, :user_id, :role, :created_by)
                """
            ),
            {"tenant": team, "user_id": user_id, "role": role, "created_by": creator},
        )
    return team


def _team_scope(team: str, user: str, namespace: str, thread_id: str) -> Scope:
    return Scope(
        tenant=team, user_id=user, namespace=namespace,
        thread_id=thread_id, shared=True,
    )


def _event_log(conn: sa.Connection, tenant: str, verb: str) -> list:
    return conn.execute(
        sa.text(
            """
            SELECT user_id, payload FROM agents_memory.investigation_events
            WHERE tenant = :tenant AND verb = :verb
            ORDER BY created_at, id
            """
        ),
        {"tenant": tenant, "verb": verb},
    ).all()


@requires_db
def test_shared_reads_unite_team_members_on_every_relaxed_path(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    mem_a = _team_scope(team, "u_a", "default", "thread-1")
    mem_b = _team_scope(team, "u_b", "default", "thread-1")

    repo.start_investigation(scope_a, title="Team FTO sweep")
    repo.record_finding(scope_a, summary="Team finding by A", status="decided")
    repo.record_ruled_out(scope_a, direction="swap material", reason="cost")
    repo.record_claim_provenance(
        scope_a, claim="Team finding by A holds up", source_ref="S",
        stance="support", quote="the quote",
    )
    repo.record_memory(mem_a, content="team memory by A", kind="note")

    # recall — covers _assert_exists (write-then-recall across members), the
    # findings read, the ruled-out read, and the p.-aliased provenance read.
    compression = repo.recall(scope_b, use_llm=False)
    assert any("Team finding by A" in s for s in compression.decided)
    assert "the quote" in compression.why

    ruled = repo.what_have_we_ruled_out(scope_b)
    assert [(r["direction"], r["reason"]) for r in ruled] == [("swap material", "cost")]

    prov = repo.provenance_for(scope_b, "Team finding by A holds up")
    assert len(prov) == 1
    assert prov[0]["quote"] == "the quote"
    assert prov[0]["redacted"] is False

    hits = repo.recall_memories(mem_b)
    assert [h["content"] for h in hits] == ["team memory by A"]

    summaries = repo.list_memories(mem_b)
    assert [
        (s["namespace"], s["thread_id"], s["memory_count"]) for s in summaries
    ] == [("default", "thread-1", 1)]

    investigations = repo.list_investigations(scope_b)
    row = next(i for i in investigations if i["id"] == inv)
    assert (row["title"], row["finding_count"], row["ruled_out_count"],
            row["provenance_count"]) == ("Team FTO sweep", 1, 1, 1)


@requires_db
def test_shared_reads_exclude_personal_rows_both_directions(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})

    # A's personal investigation + personal memory.
    pers_inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(tenant="u_a", user_id="u_a", namespace="investigation",
              thread_id=pers_inv),
        title="personal investigation",
    )
    repo.record_memory(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="pt"),
        content="personal note", kind="note",
    )

    # A's team investigation + team memory.
    team_inv = str(uuid.uuid4())
    repo.start_investigation(_team_scope(team, "u_a", "investigation", team_inv),
                             title="team investigation")
    repo.record_memory(_team_scope(team, "u_a", "default", "tt"),
                       content="team note", kind="note")

    # B's team scope must NOT see A's personal rows.
    with pytest.raises(InvestigationNotFound):
        repo.what_have_we_ruled_out(
            _team_scope(team, "u_b", "investigation", pers_inv)
        )
    assert repo.recall_memories(_team_scope(team, "u_b", "default", "pt")) == []

    # A's personal scope must NOT see A's own team rows.
    with pytest.raises(InvestigationNotFound):
        repo.what_have_we_ruled_out(
            Scope(tenant="u_a", user_id="u_a", namespace="investigation",
                  thread_id=team_inv)
        )
    assert repo.recall_memories(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="tt")
    ) == []
    personal_listing = repo.list_memories(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="x")
    )
    assert [(s["namespace"], s["thread_id"]) for s in personal_listing] == [
        ("default", "pt")
    ]


@requires_db
def test_shared_reads_isolated_between_two_teams(
    repo: MemoryRepo, conn: sa.Connection
):
    team_1 = _seed_team(conn, {"u_a": "owner"})
    team_2 = _seed_team(conn, {"u_a": "member"})

    inv_1 = str(uuid.uuid4())
    repo.start_investigation(_team_scope(team_1, "u_a", "investigation", inv_1),
                             title="team 1 investigation")
    repo.record_memory(_team_scope(team_1, "u_a", "default", "t1-thread"),
                       content="team 1 note", kind="note")

    # Same user, other team: nothing of team 1 leaks.
    with pytest.raises(InvestigationNotFound):
        repo.recall(_team_scope(team_2, "u_a", "investigation", inv_1),
                    use_llm=False)
    assert repo.recall_memories(
        _team_scope(team_2, "u_a", "default", "t1-thread")
    ) == []
    assert repo.list_memories(
        _team_scope(team_2, "u_a", "default", "anything")
    ) == []


@requires_db
def test_shared_forget_by_non_author_member_collapses_not_found(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")
    result = repo.record_memory(scope_a, content="A's team note", kind="note")

    # B is a plain member: author-only gate -> NOT_FOUND, row untouched.
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, result["memory_id"])
    assert [h["content"] for h in repo.recall_memories(scope_a)] == ["A's team note"]
    assert _event_log(conn, team, VERB_FORGET_OWNER_OVERRIDE) == []


@requires_db
def test_shared_forget_owner_override(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")
    recorded = repo.record_memory(scope_a, content="A's team note", kind="note")

    out = repo.forget_memory(scope_b, recorded["memory_id"])

    assert set(out.keys()) == {"memory_id", "status", "event_id", "owner_override"}
    assert out["memory_id"] == recorded["memory_id"]
    assert out["status"] == "forgotten"
    assert out["event_id"] == recorded["event_id"]
    assert out["owner_override"] is True

    # Distinct audit verb; the regular forget verb must NOT appear.
    override_rows = _event_log(conn, team, VERB_FORGET_OWNER_OVERRIDE)
    assert len(override_rows) == 1
    assert override_rows[0].user_id == "u_b"
    payload = override_rows[0].payload
    assert payload["actor_sub"] == "u_b"  # taken from the scope, not caller input
    assert payload["memory_id"] == recorded["memory_id"]
    assert _event_log(conn, team, "memory_forgotten") == []

    # The forget landed for every member's reads.
    assert repo.recall_memories(scope_a) == []


@requires_db
def test_shared_forget_owner_override_fails_after_role_demoted(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    scope_a = _team_scope(team, "u_a", "default", "thread-1")
    scope_b = _team_scope(team, "u_b", "default", "thread-1")

    first = repo.record_memory(scope_a, content="first note", kind="note")
    out = repo.forget_memory(scope_b, first["memory_id"])
    assert out["owner_override"] is True

    # Demote B to member on the SAME connection/transaction; the role fetch
    # inside the next forget must see it immediately (design §4.6: role is
    # re-read in-transaction, never trusted from resolve-time data).
    conn.execute(
        sa.text(
            """
            UPDATE agents_memory.memberships SET role = 'member'
            WHERE tenant = :tenant AND user_id = 'u_b'
            """
        ),
        {"tenant": team},
    )
    second = repo.record_memory(scope_a, content="second note", kind="note")
    with pytest.raises(InvestigationNotFound):
        repo.forget_memory(scope_b, second["memory_id"])
    assert [h["content"] for h in repo.recall_memories(scope_a)] == ["second note"]


@requires_db
def test_forget_memory_return_contract_author_path(repo: MemoryRepo):
    scope = _scope(namespace="default", thread_id="thread-1")
    recorded = repo.record_memory(scope, content="note", kind="note")

    out = repo.forget_memory(scope, recorded["memory_id"])

    assert set(out.keys()) == {"memory_id", "status", "event_id", "owner_override"}
    assert out["owner_override"] is False
    assert out["event_id"] == recorded["event_id"]

    # Idempotent replay of an already-forgotten row keeps the same shape.
    replay = repo.forget_memory(scope, recorded["memory_id"])
    assert replay["status"] == "forgotten"
    assert replay["owner_override"] is False
    assert replay["event_id"] == recorded["event_id"]


@requires_db
def test_shared_redact_by_non_author_member_collapses_not_found(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "owner", "u_b": "member"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])

    # Untouched: B still reads the quote through the relaxed provenance path.
    rows = repo.provenance_for(scope_b, "c1")
    assert rows[0]["quote"] == "raw quote"
    assert rows[0]["redacted"] is False


@requires_db
def test_shared_redact_owner_override(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])

    assert out["redacted"] is True
    assert out["owner_override"] is True
    # The event id whose projection wrote the claim into the semantic index —
    # the seam RagflowIndex.delete_memory(tenant, event_id) needs.
    assert out["event_id"] == rec["event_id"]

    override_rows = _event_log(conn, team, VERB_REDACT_OWNER_OVERRIDE)
    assert len(override_rows) == 1
    assert override_rows[0].user_id == "u_b"
    assert override_rows[0].payload["actor_sub"] == "u_b"
    assert override_rows[0].payload["provenance_id"] == rec["provenance_id"]
    assert _event_log(conn, team, "claim_content_redacted") == []

    # Redaction is reader-agnostic: A sees the redacted flag, quote gone.
    rows = repo.provenance_for(scope_a, "c1")
    assert rows[0]["redacted"] is True
    assert rows[0]["quote"] is None


@requires_db
def test_shared_redact_owner_override_fails_after_role_demoted(
    repo: MemoryRepo, conn: sa.Connection
):
    team = _seed_team(conn, {"u_a": "member", "u_b": "owner"})
    inv = str(uuid.uuid4())
    scope_a = _team_scope(team, "u_a", "investigation", inv)
    scope_b = _team_scope(team, "u_b", "investigation", inv)
    repo.start_investigation(scope_a)
    rec = repo.record_claim_provenance(
        scope_a, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope_b, provenance_id=rec["provenance_id"])
    assert out["owner_override"] is True

    conn.execute(
        sa.text(
            """
            UPDATE agents_memory.memberships SET role = 'member'
            WHERE tenant = :tenant AND user_id = 'u_b'
            """
        ),
        {"tenant": team},
    )
    rec_2 = repo.record_claim_provenance(
        scope_a, claim="c2", source_ref="S", stance="support", quote="raw quote 2"
    )
    with pytest.raises(InvestigationNotFound):
        repo.redact_claim_content(scope_b, provenance_id=rec_2["provenance_id"])
    rows = repo.provenance_for(scope_a, "c2")
    assert rows[0]["redacted"] is False
    assert rows[0]["quote"] == "raw quote 2"


@requires_db
def test_redact_claim_content_return_contract_author_path(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    rec = repo.record_claim_provenance(
        scope, claim="c1", source_ref="S", stance="support", quote="raw quote"
    )

    out = repo.redact_claim_content(scope, provenance_id=rec["provenance_id"])

    assert out["redacted"] is True
    assert out["owner_override"] is False
    assert out["event_id"] == rec["event_id"]

    # Idempotent replay keeps the same shape.
    replay = repo.redact_claim_content(scope, provenance_id=rec["provenance_id"])
    assert replay["redacted"] is True
    assert replay["owner_override"] is False
    assert replay["event_id"] == rec["event_id"]


# ---------------------------------------------------------------------------
# Index-projection queue backpressure (REL-04): the background projection pool
# is capped; overflow submissions are dropped, counted, and warned. The pool is
# shared process-wide, so these tests drive repo._project_to_index directly
# (no DB — the engine is never connected) with a controllable fake index and
# module-counter isolation via monkeypatch.
# ---------------------------------------------------------------------------


class _GateIndex:
    """Index whose upsert blocks until released, so submissions stay pending."""

    is_noop = False

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.calls: list[str] = []

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict | None = None,
    ) -> bool:
        self.gate.wait(timeout=10)
        self.calls.append(text)
        return True


def _drain_index_queue(deadline: float = 5.0) -> None:
    """Poll until the shared projection pool has no pending submissions."""
    end = time.monotonic() + deadline
    while repo_module._index_projection_stats()["pending"] > 0:
        assert time.monotonic() < end, "index projection queue did not drain"
        time.sleep(0.01)


@pytest.fixture
def gated_repo(monkeypatch: pytest.MonkeyPatch):
    """Repo with a blocking index and a queue cap of 3; always drains on teardown."""
    index = _GateIndex()
    repo = MemoryRepo(engine=sa.create_engine("sqlite://"), index=index)  # type: ignore[arg-type]
    monkeypatch.setattr(repo_module, "_INDEX_QUEUE_CAP", 3)
    monkeypatch.setattr(repo_module, "_index_pending", 0)
    monkeypatch.setattr(repo_module, "_index_dropped", 0)
    yield repo, index
    index.gate.set()
    _drain_index_queue()


def test_index_projection_drops_beyond_cap(
    gated_repo: tuple[MemoryRepo, _GateIndex], caplog: pytest.LogCaptureFixture
):
    repo, index = gated_repo

    with caplog.at_level(logging.WARNING, logger="extensions.memory.repo"):
        for i in range(5):
            repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    # Both workers are gated, so 3 submissions stay pending and 2 are dropped.
    stats = repo.index_projection_stats()
    assert stats["pending"] == 3
    assert stats["dropped"] == 2
    assert stats["cap"] == 3
    assert index.calls == []
    assert any("dropped" in rec.message for rec in caplog.records)

    index.gate.set()
    _drain_index_queue()
    # Two workers run concurrently, so completion order is not submission order.
    assert sorted(index.calls) == ["text-0", "text-1", "text-2"]
    assert repo.index_projection_stats()["pending"] == 0
    # Draining runs the dropped projections' survivors; the drop count sticks.
    assert repo.index_projection_stats()["dropped"] == 2


def test_index_projection_flows_below_cap(
    gated_repo: tuple[MemoryRepo, _GateIndex],
):
    repo, index = gated_repo
    index.gate.set()  # workers run immediately; nothing piles up

    for i in range(2):
        repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    _drain_index_queue()
    assert sorted(index.calls) == ["text-0", "text-1"]
    stats = repo.index_projection_stats()
    assert stats["dropped"] == 0
    assert stats["pending"] == 0


def test_index_projection_drop_counter_is_readable(
    gated_repo: tuple[MemoryRepo, _GateIndex],
):
    repo, index = gated_repo
    assert repo.index_projection_stats()["dropped"] == 0

    for i in range(4):
        repo._project_to_index("upsert_memory", "t", f"e{i}", f"text-{i}", {})

    index.gate.set()
    _drain_index_queue()
    stats = repo.index_projection_stats()
    assert stats["dropped"] == 1
    # The module-level surface matches the repo-object surface.
    assert repo_module._index_projection_stats()["dropped"] == 1


def test_load_llm_config_skips_a_placeholder_openai_key_in_favour_of_ragflow_llm():
    cfg = load_llm_config(
        {
            "OPENAI_API_KEY": "your-openai-api-key-here",
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "RAGFLOW_LLM_API_KEY": "sk-or-real-abc123",
            "RAGFLOW_LLM_BASE_URL": "https://openrouter.ai/api/v1",
        }
    )
    assert cfg.usable is True
    assert cfg.api_key == "sk-or-real-abc123"
    assert cfg.base_url == "https://openrouter.ai/api/v1"  # the pair travels together
    # A real OPENAI_* pair still wins over RAGFLOW_LLM_*.
    both = load_llm_config(
        {"OPENAI_API_KEY": "sk-real-openai", "OPENAI_BASE_URL": "https://gw.example/v1", "RAGFLOW_LLM_API_KEY": "sk-or-real", "RAGFLOW_LLM_BASE_URL": "https://openrouter.ai/api/v1"}
    )
    assert both.api_key == "sk-real-openai" and both.base_url == "https://gw.example/v1"
