"""Integrity polish (scenario-gaps item 7 remainder) — DB-backed tests.

Covers: sources upsert by (source_ref, source_version) + title/metadata writes,
confidence ∈ [0,1] validation, and the recall SQL LIMIT / char-budget end-to-end
(gap 4). Same rollback-isolation contract as test_repo.py: every test runs
inside one outer transaction that is never committed.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import text

from extensions.memory._repo_test_support import as_owner, requires_db
from extensions.memory.errors import ValidationError
from extensions.memory.recall import DEFAULT_ENVELOPE_CHAR_BUDGET, recall_fetch_limits
from extensions.memory.repo import MemoryRepo, Scope


def _scope(tenant: str = "u_a", user: str = "u_a") -> Scope:
    return Scope(
        tenant=tenant,
        user_id=user,
        namespace="investigation",
        thread_id=str(uuid.uuid4()),
    )


def _count_sources(conn: sa.Connection, scope: Scope) -> int:
    with as_owner(conn):
        return conn.execute(
            text(
                """
                SELECT count(*) FROM agents_memory.sources
                WHERE tenant = :tenant AND user_id = :user_id
                  AND investigation_id = :investigation_id
                """
            ),
            scope.as_params(),
        ).scalar_one()


# ---------------------------------------------------------------------------
# Sources upsert by (source_ref, source_version) + title/metadata writes.
# ---------------------------------------------------------------------------


@requires_db
def test_sources_upserted_by_ref_and_version(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope, title="source upsert")

    r1 = repo.record_claim_provenance(
        scope,
        claim="claim one",
        source_ref="US1",
        source_version="v1",
        source_title="First title",
        source_metadata={"kind": "patent"},
        quote="quote one",
    )
    # Same (ref, version) in the same scope -> the SAME sources row, with the
    # newest citation's title/metadata written onto it (last write wins).
    r2 = repo.record_claim_provenance(
        scope,
        claim="claim two",
        source_ref="US1",
        source_version="v1",
        source_title="Refreshed title",
        source_metadata={"kind": "patent", "jurisdiction": "US"},
    )
    assert r1["source_id"] is not None
    assert r2["source_id"] == r1["source_id"]
    with as_owner(conn):
        row = conn.execute(
            text("SELECT title, metadata FROM agents_memory.sources WHERE id = :id"),
            {"id": r1["source_id"]},
        ).first()
    assert row.title == "Refreshed title"
    assert dict(row.metadata) == {"kind": "patent", "jurisdiction": "US"}
    assert _count_sources(conn, scope) == 1


@requires_db
def test_sources_rows_differ_by_version_and_by_scope(repo: MemoryRepo, conn: sa.Connection):
    scope = _scope()
    repo.start_investigation(scope, title="versions")
    base = repo.record_claim_provenance(
        scope, claim="c", source_ref="US1", source_version="v1"
    )
    # A different source_version is a DIFFERENT source row.
    other_version = repo.record_claim_provenance(
        scope, claim="c", source_ref="US1", source_version="v2"
    )
    assert other_version["source_id"] != base["source_id"]
    # An unspecified version dedupes against another unspecified version
    # (NULLS NOT DISTINCT on the unique index).
    n1 = repo.record_claim_provenance(scope, claim="c1", source_ref="US2", quote="q")
    n2 = repo.record_claim_provenance(scope, claim="c2", source_ref="US2")
    assert n1["source_id"] == n2["source_id"]
    assert _count_sources(conn, scope) == 3

    # The same (ref, version) in a DIFFERENT investigation is a different row:
    # the uniqueness key is scoped per investigation.
    scope2 = _scope()
    repo.start_investigation(scope2, title="other investigation")
    cross = repo.record_claim_provenance(
        scope2, claim="c", source_ref="US1", source_version="v1"
    )
    assert cross["source_id"] != base["source_id"]
    assert _count_sources(conn, scope2) == 1


@requires_db
def test_source_metadata_must_be_a_mapping(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError) as exc:
        repo.record_claim_provenance(
            scope, claim="c", source_ref="S", source_metadata=["not", "a", "dict"]
        )
    assert exc.value.detail.details.get("field") == "source_metadata"


# ---------------------------------------------------------------------------
# confidence ∈ [0, 1] at the write path.
# ---------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize("bad", [1.5, 2, -0.1, "high", True, float("nan"), float("inf")])
def test_confidence_out_of_range_rejected(repo: MemoryRepo, bad):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError) as exc:
        repo.record_claim_provenance(scope, claim="c", confidence=bad)
    assert exc.value.detail.details.get("field") == "confidence"
    # Nothing was written: the invalid call raised before any event append.
    assert repo.provenance_for(scope, "c") == []


@requires_db
@pytest.mark.parametrize("ok", [0.0, 0.5, 1, 1.0])
def test_confidence_in_range_accepted(repo: MemoryRepo, ok):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(scope, claim="c", confidence=ok)
    rows = repo.provenance_for(scope, "c")
    assert len(rows) == 1
    assert rows[0]["confidence"] == pytest.approx(float(ok))


# ---------------------------------------------------------------------------
# Gap 4 end-to-end: SQL LIMIT truncation + char budget on the envelope.
# ---------------------------------------------------------------------------


@requires_db
def test_recall_fetch_limit_truncates_findings_and_reports(repo: MemoryRepo, conn: sa.Connection):
    limits = recall_fetch_limits()
    scope = _scope()
    repo.start_investigation(scope, title="long investigation")
    for i in range(limits["findings"] + 1):
        repo.record_finding(scope, summary=f"finding {i}", status="open")
    with as_owner(conn):  # one test transaction shares now(); spread the rows a second apart
        conn.execute(
            text(
                "UPDATE agents_memory.findings SET created_at = now()"
                " + make_interval(secs => split_part(summary, ' ', 2)::int)"
                " WHERE investigation_id = :inv"
            ),
            {"inv": scope.thread_id},
        )

    out = repo.recall(scope, use_llm=False, budget_chars=DEFAULT_ENVELOPE_CHAR_BUDGET)
    d = out.to_dict()

    assert d["budget"]["limit"] == DEFAULT_ENVELOPE_CHAR_BUDGET
    assert d["budget"]["used"] <= DEFAULT_ENVELOPE_CHAR_BUDGET
    assert d["budget"]["fetch"]["findings"] == {
        "limit": limits["findings"],
        "returned": limits["findings"],
    }
    # The oldest finding never reached the selection layer; the count rollup in
    # what_matters_now reflects the FETCHED set (70), not the true total.
    assert any("more open finding" in item for item in d["what_matters_now"])
    # Recall drops the oldest rows, not the newest.
    unpacked = repo.recall(scope, use_llm=False).to_dict()
    text_out = repr(unpacked)
    assert f"finding {limits['findings']}'" in text_out and "finding 0'" not in text_out


@requires_db
def test_recall_fetch_limit_truncates_provenance_and_reports(repo: MemoryRepo):
    limits = recall_fetch_limits()
    scope = _scope()
    repo.start_investigation(scope, title="heavy provenance")
    repo.record_finding(scope, summary="claim X", status="open")
    for i in range(limits["provenance"] + 1):
        repo.record_claim_provenance(
            scope, claim="claim X", stance="support", quote=f"quote {i}"
        )

    out = repo.recall(scope, use_llm=False, budget_chars=DEFAULT_ENVELOPE_CHAR_BUDGET)
    d = out.to_dict()
    assert d["budget"]["fetch"]["provenance"] == {
        "limit": limits["provenance"],
        "returned": limits["provenance"],
    }


@requires_db
def test_recall_budget_packs_long_citations(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_finding(scope, summary="claim X holds", status="open")
    for i in range(6):
        repo.record_claim_provenance(
            scope,
            claim="claim X holds",
            stance="contradict",
            source_ref=f"SRC-{i}",
            quote="x" * 500,
        )

    out = repo.recall(scope, use_llm=False, budget_chars=800)
    d = out.to_dict()
    assert set(d.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
        "items",  # I18N-10: the coded twin of the axes
        "budget",
    }
    assert d["budget"]["used"] <= 800
    assert d["budget"]["dropped"]["why"] >= 1


@requires_db
def test_recall_without_budget_keeps_legacy_envelope_shape(repo: MemoryRepo):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_finding(scope, summary="open thing", status="open")

    d = repo.recall(scope, use_llm=False).to_dict()
    assert set(d.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
        "items",  # I18N-10: the coded twin of the axes
    }


@requires_db
@pytest.mark.parametrize("bad", [0, -100, True, "6000"])
def test_recall_rejects_invalid_budget_chars(repo: MemoryRepo, bad):
    scope = _scope()
    repo.start_investigation(scope)
    with pytest.raises(ValidationError) as exc:
        repo.recall(scope, budget_chars=bad)
    assert exc.value.detail.details.get("field") == "budget_chars"
