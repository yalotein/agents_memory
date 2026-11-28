"""
Provenance reads and citation attachment (DB + pure).

provenance_for shape/leak/created_at, the Citation wire shape, and the
pure citation-assignment regression guard (one claim lands on ONE finding).
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import (
    _scope,
    _seed_team,
    _select,
    requires_db,
)

from agents_memory.memory.recall import Citation, FindingRow, ProvenanceRow
from agents_memory.memory.repo import MemoryRepo, Scope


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
def test_provenance_for_does_not_leak_other_scopes_claim(repo: MemoryRepo, conn: sa.Connection):
    """Same claim text under two users stays partitioned by scope."""
    inv = str(uuid.uuid4())
    team = _seed_team(conn, {"u_a": "member", "u_b": "member"})
    a = Scope(tenant=team, user_id="u_a", namespace="investigation", thread_id=inv)
    b = Scope(tenant=team, user_id="u_b", namespace="investigation", thread_id=inv)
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


def test_citation_to_dict_shape():
    c = Citation(source_ref="S", stance="support", quote="q", confidence=0.5)
    assert c.to_dict() == {
        "source_ref": "S",
        "stance": "support",
        "quote": "q",
        "confidence": 0.5,
    }


# --------------------------------------------------------------------------
# CITATION ATTACHMENT — a claim must land on ONE finding, not every near-dup.
# (regression guard for the over-attach / over-contested-tag weakness)
# --------------------------------------------------------------------------


def _contested_count(slice_) -> int:
    return sum(1 for x in slice_.what_matters_now if "[contested]" in x)


def _quote_occurrences(slice_, quote: str) -> int:
    return sum(1 for (_concl, cites) in slice_.why_items for c in cites if c.quote == quote)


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
# CITATION ATTACHMENT BY LABEL: a source goes to its own claim, never to a
# finding that repeats the claim's text (AMMEM-2).
# --------------------------------------------------------------------------

_TEXT = "Rent controls reduce the supply of new housing"
_CLAIM = FindingRow(
    f"[A1 unanswered] Research Analyst (support): {_TEXT}",
    "open",
    detail={"kind": "claim", "label": "A1"},
    seq=0,
)
_BLIND_SPOT = FindingRow(
    f"[blind spot: unanswered_attack] {_TEXT}",
    "open",
    detail={"kind": "blind_spot", "source": "unanswered_attack", "basis": ["A1"]},
    seq=1,
)


def test_a_source_goes_to_its_own_claim_by_label_not_to_a_blind_spot_repeating_its_text():
    """What agents_debate publishes for an unanswered claim with a source: the claim under its
    label and the seat's name, a blind spot whose text is the claim's, and a source whose
    metadata carries the claim's label. On text alone a seat name of two or more words left the
    blind spot the better match: it took the source, the claim read ``no_provenance`` and the
    blind spot read supported."""
    source = ProvenanceRow(
        claim=_TEXT, stance="support", source_ref="https://example.org/pilot", label="A1", seq=0
    )

    s = _select(findings=[_CLAIM, _BLIND_SPOT], provenance=[source])

    assert s.still_open == [_BLIND_SPOT.summary]  # the claim has its source; the gap is the spot
    assert [item["gap"] for item in s.items["still_open"]] == ["no_provenance"]
    assert [conclusion for conclusion, _ in s.why_items] == [_CLAIM.summary]


@pytest.mark.parametrize("seat", ["Omar", "Lin", "反方", "Research Analyst", "反对方一"])
def test_the_label_decides_whatever_the_seat_name_is(seat: str):
    """With a label, the seat's name no longer matters; one-token and two-word names agree."""
    claim = FindingRow(
        f"[A1 unanswered] {seat} (support): {_TEXT}",
        "open",
        detail={"kind": "claim", "label": "A1"},
    )
    s = _select(
        findings=[claim, _BLIND_SPOT],
        provenance=[
            ProvenanceRow(claim=_TEXT, stance="support", source_ref="S", label="A1", seq=0)
        ],
    )
    assert s.still_open == [_BLIND_SPOT.summary]


def test_a_label_no_finding_carries_falls_back_to_the_text_match():
    """Rows written without labels, or by another publisher, keep the text match."""
    s = _select(
        findings=[_CLAIM, _BLIND_SPOT],
        provenance=[
            ProvenanceRow(claim=_TEXT, stance="support", source_ref="S", label="Z9", seq=0)
        ],
    )
    # On text alone the blind spot out-scores the claim here: three label tokens against the
    # claim's five go unmatched. That is the fallback, and the label is what overrides it.
    assert [conclusion for conclusion, _ in s.why_items] == [_BLIND_SPOT.summary]
    assert s.still_open == [_CLAIM.summary]


@requires_db
def test_recall_reads_the_sources_label_and_gives_a_source_to_its_own_claim(repo: MemoryRepo):
    """Through the recall SELECT: the label comes from the source's metadata."""
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_finding(
        scope, summary=_CLAIM.summary, detail=dict(_CLAIM.detail), idempotency_key="ad:d:claim:A1"
    )
    repo.record_finding(
        scope,
        summary=_BLIND_SPOT.summary,
        detail=dict(_BLIND_SPOT.detail),
        idempotency_key="ad:d:blind_spot:1",
    )
    repo.record_claim_provenance(
        scope,
        claim=_TEXT,
        source_ref="https://example.org/pilot",
        stance="support",
        source_metadata={"schema": "debate/1", "label": "A1"},
        idempotency_key="ad:d:source:A1:support:s1",
    )

    recalled = repo.recall(scope)

    assert recalled.still_open == [_BLIND_SPOT.summary]


@requires_db
def test_provenance_for_includes_created_at(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(scope, claim="c", source_ref="S", stance="support", quote="q")
    rows = repo.provenance_for(scope, "c")
    assert len(rows) == 1
    assert rows[0]["created_at"] and "T" in rows[0]["created_at"]


# --------------------------------------------------------------------------
# Idempotency replay
# --------------------------------------------------------------------------


@requires_db
def test_get_provenance_by_claim_id_and_normalized_claim(repo: MemoryRepo):
    from agents_memory.memory.repo_reads import claim_id

    scope = _scope()
    repo.start_investigation(scope)
    rec = repo.record_claim_provenance(scope, claim="Claim  1 Reads On Ref A", source_ref="doc-1")
    assert rec["claim_id"] == claim_id("claim 1 reads on ref a")
    assert len(repo.get_provenance(scope, claim_id=rec["claim_id"])["provenance"]) == 1
    assert len(repo.get_provenance(scope, claim=" claim 1 reads\ton ref A")["provenance"]) == 1
    near = repo.get_provenance(scope, claim="claim 1 reads")
    assert near["provenance"] == [] and near["warnings"][0]["code"] == "NEAR_MATCHES"
    assert near["warnings"][0]["details"]["candidates"] == [
        {"claim_id": rec["claim_id"], "claim": "Claim  1 Reads On Ref A"}
    ]


@requires_db
def test_non_ascii_claims_are_found_by_their_returned_id(repo: MemoryRepo):  # MCQ-12
    scope = _scope()
    repo.start_investigation(scope)
    for claim in ("the\u00a0flange is anticipated", "Élan claim"):
        rec = repo.record_claim_provenance(scope, claim=claim, source_ref="doc-1")
        rows = repo.get_provenance(scope, claim_id=rec["claim_id"])["provenance"]
        assert [r["claim"] for r in rows] == [claim]
        assert len(repo.get_provenance(scope, claim=claim.upper())["provenance"]) == 1


@requires_db
def test_claims_recorded_before_0024_get_pythons_id(repo: MemoryRepo, conn: sa.Connection):
    from agents_memory.memory.migrate import _backfill_claim_ids
    from agents_memory.memory.repo_reads import claim_id

    scope = _scope()
    repo.start_investigation(scope)
    claims = ["\u00a0the flange is anticipated", "该权利要求被引用文献A预见\u3000"]
    for claim in claims:
        repo.record_claim_provenance(scope, claim=claim, source_ref="doc-1")
    conn.execute(sa.text("RESET ROLE"))  # the migrate role, as migrate.py runs it
    cols = "investigation_id, tenant, user_id, event_id, claim, source_id"
    rows = conn.execute(
        sa.text(
            f"DELETE FROM agents_memory.claim_provenance WHERE tenant = :t"
            f" AND investigation_id = CAST(:i AS uuid) RETURNING {cols}"
        ),
        {"t": scope.tenant, "i": scope.thread_id},
    ).mappings()
    for row in list(rows):  # re-inserted the way a pre-0024 build writes: no claim_id (F3)
        conn.execute(
            sa.text(
                f"INSERT INTO agents_memory.claim_provenance ({cols})"
                " VALUES (:investigation_id, :tenant, :user_id, :event_id, :claim, :source_id)"
            ),
            dict(row),
        )
    assert repo.get_provenance(scope, claim=claims[0])["provenance"] == []  # SQL id, not ours
    _backfill_claim_ids(conn)  # F2
    for claim in claims:
        by_id = repo.get_provenance(scope, claim_id=claim_id(claim))["provenance"]
        assert [r["claim"] for r in by_id] == [claim]
        assert len(repo.get_provenance(scope, claim=claim)["provenance"]) == 1


@requires_db
def test_get_provenance_without_a_claim_lists_the_investigation(
    repo: MemoryRepo, monkeypatch
):  # RC-48, MUI-01
    import pytest

    from agents_memory.memory import repo_provenance
    from agents_memory.memory.errors import ValidationError

    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(
        scope, claim="first claim", source_ref="a.pdf", source_title="Report A", stance="support"
    )
    repo.record_claim_provenance(
        scope, claim="second claim", source_ref="b.pdf", stance="contradict", quote="q"
    )
    every = repo.get_provenance(scope)
    assert sorted((r["claim"], r["source_title"]) for r in every["provenance"]) == [
        ("first claim", "Report A"),
        ("second claim", None),
    ]
    assert (every["claim_id"], every["truncated"]) == (None, False)
    assert "truncated" not in repo.get_provenance(scope, claim="first claim")
    monkeypatch.setattr(repo_provenance, "ALL_PROVENANCE_CAP", 1)
    capped = repo.get_provenance(scope)
    assert (len(capped["provenance"]), capped["truncated"]) == (1, True)
    with pytest.raises(ValidationError):
        repo.get_provenance(scope, claim="first claim", claim_id="x")
