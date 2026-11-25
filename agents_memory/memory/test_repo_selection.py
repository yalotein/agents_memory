"""
Selection layer (pure, deterministic, NO DB). The live quality win.

select_salient axes, ranking, rollup, determinism.
"""

from __future__ import annotations

from _repo_test_support import _select

from agents_memory.memory.recall import (
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    heuristic_narrative,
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
    """A line is its summary alone; which gap it is travels as a code beside it (I-048 a)."""
    s = _select(
        findings=[
            FindingRow("finding with zero provenance", "open", seq=0),
            FindingRow("finding with uncertain only", "open", seq=1),
        ],
        provenance=[ProvenanceRow(claim="finding with uncertain only", stance="uncertain", seq=0)],
    )
    assert s.still_open == ["finding with zero provenance", "finding with uncertain only"]
    assert s.items["still_open"] == [
        {"summary": "finding with zero provenance", "gap": "no_provenance"},
        {"summary": "finding with uncertain only", "gap": "weak_evidence"},
    ]


def test_no_english_note_is_glued_onto_a_recalled_line():  # I-048 a, I18N-10
    """The note of a line without a supporting source is a code in ``items``; no axis words it."""
    s = _select(
        findings=[
            FindingRow("finding with zero provenance", "open", seq=0),
            FindingRow("finding with uncertain only", "open", seq=1),
        ],
        provenance=[ProvenanceRow(claim="finding with uncertain only", stance="uncertain", seq=0)],
    )
    narrated = heuristic_narrative(s)
    lines = [s.still_open, s.what_matters_now, s.decided, narrated["still_open"]]
    assert not any(
        note in repr(lines)
        for note in ("no provenance recorded", "uncertain/contradicting", "contradicting evidence")
    )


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


def test_select_matches_chinese_claims_without_spaces():
    """A reworded Chinese claim still finds its finding; an unrelated one does not (I18N-02)."""
    s = _select(
        findings=[
            FindingRow("该化合物抑制激酶活性", "open", seq=0),
            FindingRow("专利保护期至二零三零年", "open", seq=1),
        ],
        provenance=[
            ProvenanceRow(
                claim="实验显示该化合物明显抑制激酶", stance="contradict", source_ref="CN1", seq=0
            ),
        ],
    )
    assert [(c, [x.source_ref for x in cites]) for c, cites in s.why_items] == [
        ("该化合物抑制激酶活性", ["CN1"])
    ]


def test_chinese_glue_pairs_do_not_relate_unrelated_sentences():
    """Shared 我们/这个/可以 or one shared word is not a match; a reworded duplicate still is."""
    from agents_memory.memory.recall_select import _relatedness

    assert (
        _relatedness("我们发现这个化合物可以抑制肿瘤生长", "我们认为这个专利的权利要求可以被无效")
        is None
    )
    assert _relatedness("该化合物抑制激酶活性", "专利化合物保护期") is None
    assert _relatedness("化合物X抑制肿瘤生长", "化合物X能显著抑制肿瘤的生长") is not None
