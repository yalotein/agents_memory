"""
Recall reads: compression shape, cross-scope isolation, windows, listings.

The recall_investigation envelope, tenant/user isolation of recall, the
half-open [since, until) windows (with direct-insert helpers) and the
listing endpoints.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import (
    _T0,
    _T1,
    _T2,
    _T3,
    _insert_finding_at,
    _insert_memory_at,
    _scope,
    _seed_team,
    as_owner,
    requires_db,
)

from agents_memory.memory.errors import InvestigationNotFound, ValidationError
from agents_memory.memory.repo import MemoryRepo, Recall, Scope


@requires_db
def test_recall_returns_compression_shape_not_timeline(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope, title="FTO on widget X")
    repo.record_finding(scope, summary="Prior art A anticipates claim 1", status="decided")
    repo.record_finding(scope, summary="Need to check claim 4 against ref B", status="open")
    repo.record_finding(scope, summary="Open item with a source", status="open")
    repo.record_ruled_out(scope, direction="design-around via material swap", reason="cost")
    repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US1234567B2",
        stance="contradict",
        locator={"page": 4, "figure": "2"},
        quote="A widget comprising a flange...",
    )
    repo.record_claim_provenance(
        scope, claim="Open item with a source", source_ref="US999", stance="support", quote="holds"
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
    # (evidence gaps) must NOT be the same list — that was the relabel bug. The lists
    # differ by what is in them, not by wording: the open item with a source is a
    # priority and not a gap.
    assert sorted(d["what_matters_now"]) == [
        "Need to check claim 4 against ref B",
        "Open item with a source",
    ]
    assert d["still_open"] != d["what_matters_now"]

    # The open finding without a supporting source surfaces as a GAP: the line is the
    # summary alone, and the gap is a code beside it (I-048 a).
    assert d["still_open"] == ["Need to check claim 4 against ref B"]
    coded = repo.recall(scope, with_items=True).to_dict()
    assert coded["items"]["still_open"] == [
        {"summary": "Need to check claim 4 against ref B", "gap": "no_provenance"}
    ]

    # `why` is a real rationale grounded in citations (source + quote + stance),
    # NOT a count tally like "N provenance link(s)".
    assert "provenance link" not in d["why"]
    # The contended/cited conclusion carries its actual source ref and stance.
    assert "US1234567B2" in d["why"]
    assert "contradict" in d["why"]


@requires_db
def test_cross_user_isolation_recall_is_not_found(repo: MemoryRepo, conn: sa.Connection):
    """User B must NOT be able to recall user A's investigation."""
    inv = str(uuid.uuid4())
    team = _seed_team(conn, {"u_a": "member", "u_b": "member"})
    a = Scope(tenant=team, user_id="u_a", namespace="investigation", thread_id=inv)
    # Same tenant + same investigation_id, different user.
    b = Scope(tenant=team, user_id="u_b", namespace="investigation", thread_id=inv)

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
def test_cross_tenant_isolation_recall_is_not_found(repo: MemoryRepo, conn: sa.Connection):
    """Tenant Y must NOT be able to recall tenant X's investigation."""
    inv = str(uuid.uuid4())
    tenant_x, tenant_y = _seed_team(conn, {"u": "member"}), _seed_team(conn, {"u": "member"})
    x = Scope(tenant=tenant_x, user_id="u", namespace="investigation", thread_id=inv)
    y = Scope(tenant=tenant_y, user_id="u", namespace="investigation", thread_id=inv)

    repo.start_investigation(x)
    repo.record_finding(x, summary="X tenant finding", status="open")

    # X sees its own open finding (it surfaces as a gap — no provenance yet).
    assert any("X tenant finding" in s for s in repo.recall(x).still_open)
    with pytest.raises(InvestigationNotFound):
        repo.recall(y)


@requires_db
def test_recall_memories_window_boundaries(repo: MemoryRepo, conn: sa.Connection):
    """Half-open window [since, until): row AT since is in, row AT until is out."""
    scope = _scope(namespace="work")
    for content, ts in (("m0", _T0), ("m1", _T1), ("m2", _T2), ("m3", _T3)):
        _insert_memory_at(conn, scope, content=content, created_at=ts)

    contents = lambda **kw: {m["content"] for m in repo.recall_memories(scope, **kw)}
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
    base = {"tenant": "u_a", "user_id": "u_a"}
    _insert_memory_at(
        conn, Scope(**base, namespace="default", thread_id="t1"), content="personal", created_at=_T1
    )
    _insert_memory_at(
        conn, Scope(**base, namespace="agent", thread_id="s1"), content="episode", created_at=_T1
    )
    _insert_memory_at(
        conn,
        Scope(**base, namespace="project-x", thread_id="p1"),
        content="project",
        created_at=_T1,
    )

    exact = Scope(**base, namespace="default", thread_id="t1")
    assert [m["content"] for m in repo.recall_memories(exact)] == ["personal"]
    union = {m["content"] for m in repo.recall_memories(exact, cross_scope=True)}
    assert union == {"personal", "episode", "project"}


@requires_db
def test_recall_memories_cross_scope_still_isolates_users(repo: MemoryRepo, conn: sa.Connection):
    """Cross-scope unions namespaces but NEVER crosses (tenant, user)."""
    team = _seed_team(conn, {"u_a": "member", "u_b": "member"})
    a = {"tenant": team, "user_id": "u_a"}
    _insert_memory_at(
        conn, Scope(**a, namespace="default", thread_id="t1"), content="A personal", created_at=_T1
    )
    _insert_memory_at(
        conn, Scope(**a, namespace="agent", thread_id="s1"), content="A episode", created_at=_T1
    )
    b_scope = Scope(tenant=team, user_id="u_b", namespace="default", thread_id="t1")

    assert repo.recall_memories(b_scope, cross_scope=True) == []


@requires_db
def test_recall_investigation_since_window_filters_compression_inputs(
    repo: MemoryRepo, conn: sa.Connection
):
    """Weekly-delta: recall(since=...) compresses only in-window activity."""
    scope = _scope()
    repo.start_investigation(scope)
    _insert_finding_at(conn, scope, summary="old settled finding", status="decided", created_at=_T0)
    _insert_finding_at(conn, scope, summary="new settled finding", status="decided", created_at=_T3)

    both = repo.recall(scope)
    assert any("old settled finding" in s for s in both.decided)

    delta = repo.recall(scope, since="2026-09-21")
    assert any("new settled finding" in s for s in delta.decided)
    assert not any("old settled finding" in s for s in delta.decided)


@requires_db
def test_list_investigations_since_window(repo: MemoryRepo, conn: sa.Connection):
    inv_old, inv_new = str(uuid.uuid4()), str(uuid.uuid4())
    with as_owner(conn):
        for inv, ts in ((inv_old, _T0), (inv_new, _T3)):
            conn.execute(
                sa.text(
                    """
                    INSERT INTO agents_memory.investigation_events
                        (investigation_id, tenant, user_id, verb, event_version,
                         payload, created_at)
                    VALUES (:g, 'u_a', 'u_a', 'investigation_started', 1,
                            '{}'::jsonb, :ts)
                    """
                ),
                {"g": inv, "ts": ts},
            )

    listing = Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="listing")
    all_ids = {r["id"] for r in repo.list_investigations(listing)}
    assert all_ids == {inv_old, inv_new}
    windowed = {r["id"] for r in repo.list_investigations(listing, since="2026-09-21")}
    assert windowed == {inv_new}


@requires_db
def test_list_investigations_namespace_filter(repo: MemoryRepo):
    """The optional namespace filter de-noises the listing: investigation
    groups surface via their ``investigation_started`` event; memory event
    groups declare their namespace in the ``memory_recorded`` payload."""
    inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(tenant="u_a", user_id="u_a", namespace="investigation", thread_id=inv),
        title="FTO widget X",
    )
    repo.record_memory(
        Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="thread-1"),
        content="always use pytest",
        kind="preference",
    )

    listing = Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="listing")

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
    listing = Scope(tenant="u_a", user_id="u_a", namespace="default", thread_id="listing")
    with pytest.raises(ValidationError):
        repo.list_investigations(listing, namespace="   ")


@requires_db
def test_list_memories_window(repo: MemoryRepo, conn: sa.Connection):
    base = {"tenant": "u_a", "user_id": "u_a"}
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
def test_forget_by_id_across_threads(repo: MemoryRepo):
    me = f"u_{uuid.uuid4().hex[:12]}"
    mem = repo.record_memory(_scope(me, me, "project-x", "t1"), "n", kind="note")
    out = repo.forget_by_id(_scope(me, me, "default", "default"), mem["memory_id"])
    assert out["status"] == "forgotten" and out["deleted"] is True
    again = repo.forget_by_id(_scope(me, me, "default", "default"), mem["memory_id"])
    assert again["already_deleted"] is True
    with pytest.raises(InvestigationNotFound):  # another user's personal scope cannot see it
        repo.forget_by_id(_scope("u_other", "u_other", "default", "default"), mem["memory_id"])


@requires_db
def test_investigation_namespace_is_reserved(repo: MemoryRepo):
    with pytest.raises(ValidationError) as exc:
        repo.record_memory(_scope("u_r", "u_r"), "n", kind="note")
    assert exc.value.detail.details == {"field": "namespace"}
