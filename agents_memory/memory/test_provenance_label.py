"""A citation keeps its own label (``claim_provenance.source_label``, migration 0026).

recall attaches a source to the finding of that label (``recall_select``); the pure tests of that
rule are in ``test_repo_provenance.py``. These run it through the store.
"""

from __future__ import annotations

import sqlalchemy as sa
from _repo_test_support import _scope, as_owner, requires_db

from agents_memory.memory.recall import FindingRow
from agents_memory.memory.repo import MemoryRepo

_TEXT_A = "Rent controls reduce the supply of new housing"
_TEXT_B = "Rent controls benefit sitting tenants"
_CLAIM_A = FindingRow(
    f"[A1 unanswered] Research Analyst (support): {_TEXT_A}",
    "open",
    detail={"kind": "claim", "label": "A1"},
    seq=0,
)
_CLAIM_B = FindingRow(
    f"[B2 unanswered] Lin (oppose): {_TEXT_B}",
    "open",
    detail={"kind": "claim", "label": "B2"},
    seq=1,
)
_NO_GAPS = "No evidence gaps — every open finding has supporting provenance."


def _labels(conn: sa.Connection, investigation_id: str) -> list[tuple]:
    # A bare app read sets no caller context: row-level security hides the rows.
    with as_owner(conn):
        rows = conn.execute(
            sa.text(
                "SELECT claim, source_label FROM agents_memory.claim_provenance"
                " WHERE investigation_id = CAST(:i AS uuid) ORDER BY claim"
            ),
            {"i": investigation_id},
        ).all()
    return [tuple(row) for row in rows]


@requires_db
def test_one_source_cited_for_two_clains_gives_each_claim_its_own_citation(
    repo: MemoryRepo, conn: sa.Connection
):
    """The ``sources`` row is shared by every citation of one document and keeps the newest
    citation's metadata. With the label read from there, one document cited for two claims moved
    the first claim's citation to the second: the first read ``no_provenance`` and the second
    carried both."""
    scope = _scope()
    repo.start_investigation(scope)
    for label, finding in (("A1", _CLAIM_A), ("B2", _CLAIM_B)):
        repo.record_finding(
            scope,
            summary=finding.summary,
            detail=dict(finding.detail),
            idempotency_key=f"ad:d:{label}",
        )
    ref = "https://example.org/pilot"
    for label, claim_text in (("A1", _TEXT_A), ("B2", _TEXT_B)):
        repo.record_claim_provenance(
            scope,
            claim=claim_text,
            source_ref=ref,
            stance="support",
            source_metadata={"schema": "debate/1", "label": label},
            idempotency_key=f"ad:d:source:{label}:s1",
        )

    recalled = repo.recall(scope, with_items=True)

    # Neither claim reads no_provenance, and the second does not carry the first's citation.
    assert recalled.still_open == [_NO_GAPS]
    assert recalled.items["still_open"] == []
    assert recalled.why.count(f"support via {ref}") == 2
    assert [recalled.why.count(finding.summary) for finding in (_CLAIM_A, _CLAIM_B)] == [1, 1]
    assert _labels(conn, scope.thread_id) == [(_TEXT_B, "B2"), (_TEXT_A, "A1")]  # by claim text


@requires_db
def test_a_citation_keeps_a_label_only_when_its_source_metadata_holds_a_string(
    repo: MemoryRepo, conn: sa.Connection
):
    scope = _scope()
    repo.start_investigation(scope)
    repo.record_claim_provenance(
        scope, claim="c1", source_ref="doc", source_metadata={"label": 7}, idempotency_key="k1"
    )
    repo.record_claim_provenance(
        scope, claim="c2", source_ref="doc", source_metadata={"label": "L2"}, idempotency_key="k2"
    )
    repo.record_claim_provenance(
        scope, claim="c3", source_metadata={"label": "L3"}, idempotency_key="k3"
    )  # no source

    assert _labels(conn, scope.thread_id) == [("c1", None), ("c2", "L2"), ("c3", None)]
