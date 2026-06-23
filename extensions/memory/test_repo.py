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

import uuid

import pytest
import sqlalchemy as sa

from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import (
    InvestigationNotFound,
    MemoryErrorCode,
    MemoryStoreUnavailable,
    ValidationError,
)
from extensions.memory.repo import MemoryRepo, Recall, Scope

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


def _scope(tenant: str = "t_test", user: str = "u_a") -> Scope:
    return Scope(tenant=tenant, user_id=user, investigation_id=str(uuid.uuid4()))


# --------------------------------------------------------------------------
# Scope validation (no DB needed)
# --------------------------------------------------------------------------


def test_scope_rejects_empty_dimensions():
    for kwargs in (
        {"tenant": "", "user_id": "u", "investigation_id": "i"},
        {"tenant": "t", "user_id": "  ", "investigation_id": "i"},
        {"tenant": "t", "user_id": "u", "investigation_id": ""},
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

    # Decided vs open are separated (compression, not a dump).
    assert "Prior art A anticipates claim 1" in d["decided"]
    assert "Need to check claim 4 against ref B" in d["still_open"]
    assert "Need to check claim 4 against ref B" in d["what_matters_now"]
    assert "Prior art A anticipates claim 1" not in d["still_open"]

    # `why` is a synthesized rationale, not a verbatim log.
    assert "ruled out" in d["why"]
    assert "provenance link" in d["why"]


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
    a = Scope(tenant="t_test", user_id="u_a", investigation_id=inv)
    # Same tenant + same investigation_id, different user.
    b = Scope(tenant="t_test", user_id="u_b", investigation_id=inv)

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
    x = Scope(tenant="tenant_x", user_id="u", investigation_id=inv)
    y = Scope(tenant="tenant_y", user_id="u", investigation_id=inv)

    repo.start_investigation(x)
    repo.record_finding(x, summary="X tenant finding", status="open")

    assert repo.recall(x).still_open == ["X tenant finding"]
    with pytest.raises(InvestigationNotFound):
        repo.recall(y)


@requires_db
def test_provenance_for_does_not_leak_other_scopes_claim(repo: MemoryRepo):
    """Same claim text under two users stays partitioned by scope."""
    inv = str(uuid.uuid4())
    a = Scope(tenant="t_test", user_id="u_a", investigation_id=inv)
    b = Scope(tenant="t_test", user_id="u_b", investigation_id=inv)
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
