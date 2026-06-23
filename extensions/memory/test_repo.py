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


# --------------------------------------------------------------------------
# SELECTION LAYER — pure, deterministic, NO DB. The live quality win.
# --------------------------------------------------------------------------

from extensions.memory.recall import (  # noqa: E402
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
    args = dict(
        findings=[
            FindingRow("f1", "open", detail={"risk": "high"}, seq=0),
            FindingRow("f2", "decided", seq=1),
        ],
        provenance=[ProvenanceRow(claim="f1", stance="contradict", source_ref="S", seq=0)],
        ruled_out=[RuledOutRow("dir", "why")],
    )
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
    contested = [x for x in s.what_matters_now if "[contested]" in x][0]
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
    summaries = repo.list_memories(tenant=scope.tenant, user_id=scope.user_id)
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

    summaries = repo.list_memories(tenant=scope1.tenant, user_id=scope1.user_id)
    keys = {(s["namespace"], s["thread_id"]) for s in summaries}
    assert ("default", "thread-1") in keys
    assert ("project-x", "thread-2") in keys
