"""Recall envelope char budget + SQL fetch limits (wedge gap 4).

Pure tests over :mod:`agents_memory.memory.recall` — no DB. The DB-backed end-to-end
proof (SQL LIMIT truncation + budget block in the tool envelope) lives in
``test_integrity_polish.py``.
"""

from __future__ import annotations

import pytest

from agents_memory.memory.errors import ValidationError
from agents_memory.memory.recall import (
    DEFAULT_ENVELOPE_CHAR_BUDGET,
    DEFAULT_TOP_N,
    RECALL_FETCH_HEADROOM,
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    heuristic_narrative,
    narrate,
    pack_envelope,
    recall_fetch_limits,
    select_salient,
    validate_budget_chars,
)

INV = "inv-budget"


def _select(**overrides):
    base = {
        "investigation_id": INV,
        "findings": [],
        "ruled_out": [],
        "provenance": [],
    }
    base.update(overrides)
    return select_salient(**base)


def _uniform_items(prefix: str, n: int, width: int = 60) -> list[str]:
    """N same-length strings so packing keeps an ordered PREFIX (skip-continue
    degenerates to prefix when every item costs the same)."""
    return [(prefix + str(i)).ljust(width, ".") for i in range(n)]


def _envelope(why_items=4, **list_axes):
    """A heuristic envelope with controllable, uniform-size axes."""
    findings = [
        FindingRow(f"finding {i}", "open", detail={"risk": "high"}, seq=i) for i in range(4)
    ]
    prov = [
        ProvenanceRow(
            claim=f"finding {i}",
            stance="contradict",
            source_ref=f"SRC-{i}",
            quote=f"quote {i}",
            seq=i,
        )
        for i in range(why_items)
    ]
    slice_ = _select(findings=findings, provenance=prov)
    return heuristic_narrative(slice_)


# ---------------------------------------------------------------------------
# SQL fetch limits — headroom over the selection-layer count caps.
# ---------------------------------------------------------------------------


def test_fetch_limits_are_headroom_over_count_caps():
    limits = recall_fetch_limits()
    # 10x the what_matters_now top-N for the two finding-ish tables...
    assert limits["findings"] == RECALL_FETCH_HEADROOM * DEFAULT_TOP_N == 70
    assert limits["ruled_out"] == RECALL_FETCH_HEADROOM * DEFAULT_TOP_N == 70
    # ...and 10x top-N x max-cites-per-claim for provenance (4 receipts per
    # surfaced conclusion, each provenance row attachable to exactly one finding).
    assert limits["provenance"] == RECALL_FETCH_HEADROOM * DEFAULT_TOP_N * 4 == 280


def test_envelope_char_budget_has_a_sensible_default():
    assert isinstance(DEFAULT_ENVELOPE_CHAR_BUDGET, int)
    assert DEFAULT_ENVELOPE_CHAR_BUDGET >= 1000


# ---------------------------------------------------------------------------
# validate_budget_chars
# ---------------------------------------------------------------------------


def test_validate_budget_chars_passthrough():
    assert validate_budget_chars(None) is None
    assert validate_budget_chars(6000) == 6000
    assert validate_budget_chars(1) == 1


@pytest.mark.parametrize("bad", [True, False, 0, -5, 3.5, "6000", [100]])
def test_validate_budget_chars_rejects_non_positive_int(bad):
    with pytest.raises(ValidationError) as exc:
        validate_budget_chars(bad)
    assert exc.value.detail.details.get("field") == "budget_chars"


# ---------------------------------------------------------------------------
# pack_envelope — deterministic greedy packing, honest report.
# ---------------------------------------------------------------------------


def test_pack_keeps_highest_salience_first_and_reports_honestly():
    envelope = _envelope()
    envelope["what_matters_now"] = _uniform_items("wmn", 3)
    envelope["still_open"] = _uniform_items("so", 3)
    envelope["decided"] = _uniform_items("dec", 3)
    item_cost = 60 + 4  # _content_cost: len + 4 serialization allowance
    # Room for exactly 5 items: all 3 priorities + 2 of the 3 why clauses.
    limit = item_cost * 5

    packed, report = pack_envelope(envelope, limit=limit)

    # Four axes intact; the budget is never exceeded.
    assert set(packed.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
    }
    assert report["limit"] == limit
    assert report["used"] <= limit
    # The reported total is exactly the kept content cost: full-cost list items
    # plus clause costs with the why joiner on all but the first kept clause.
    expected_used = sum(len(i) + 4 for i in packed["what_matters_now"]) + sum(
        len(c) + 4 + (3 if j else 0) for j, c in enumerate(packed["why"].split(" | "))
    )
    assert report["used"] == expected_used
    # what_matters_now fully kept (highest salience)...
    assert packed["what_matters_now"] == envelope["what_matters_now"]
    # ...why kept a PREFIX of its clauses...
    clauses = envelope["why"].split(" | ")
    assert packed["why"] == " | ".join(clauses[:2])
    assert report["dropped"]["why"] == len(clauses) - 2
    # ...and the lower-salience axes dropped everything, counted.
    assert packed["still_open"] == []
    assert packed["decided"] == []
    assert report["dropped"]["still_open"] == 3
    assert report["dropped"]["decided"] == 3
    assert report["dropped"]["what_matters_now"] == 0


def test_pack_is_deterministic():
    envelope = _envelope()
    limit = 300
    a, report_a = pack_envelope(envelope, limit=limit)
    b, report_b = pack_envelope(envelope, limit=limit)
    assert a == b
    assert report_a == report_b


def test_pack_used_equals_kept_content_cost():
    envelope = _envelope()
    _packed, report = pack_envelope(envelope, limit=10_000)
    assert report["dropped"] == {
        "what_matters_now": 0,
        "why": 0,
        "still_open": 0,
        "decided": 0,
    }
    assert report["used"] > 0


def test_pack_tiny_budget_drops_everything_but_keeps_axes():
    envelope = _envelope()
    packed, report = pack_envelope(envelope, limit=1)
    assert packed["what_matters_now"] == []
    assert packed["still_open"] == []
    assert packed["decided"] == []
    assert packed["why"] == ""
    assert report["used"] == 0
    assert report["dropped"]["what_matters_now"] == len(envelope["what_matters_now"])
    assert report["dropped"]["still_open"] == len(envelope["still_open"])
    assert report["dropped"]["decided"] == len(envelope["decided"])
    assert report["dropped"]["why"] == len(envelope["why"].split(" | "))


def test_pack_rejects_bad_limit():
    with pytest.raises(ValidationError):
        pack_envelope(_envelope(), limit=0)


def test_pack_does_not_mutate_input():
    envelope = _envelope()
    snapshot = {k: (list(v) if isinstance(v, list) else v) for k, v in envelope.items()}
    pack_envelope(envelope, limit=100)
    assert envelope == snapshot


# ---------------------------------------------------------------------------
# Narrative citation fidelity — the LLM path may only reference the
# deterministic `why` citations (markers into the provided citation index).
# ---------------------------------------------------------------------------


def _contended_slice():
    return _select(
        findings=[FindingRow("claim X holds", "open", detail={"risk": "high"}, seq=0)],
        provenance=[
            ProvenanceRow(
                claim="claim X holds",
                stance="contradict",
                source_ref="US999",
                quote="the device lacks the flange",
                seq=0,
            )
        ],
    )


def test_narrate_accepts_in_range_citation_markers():
    slice_ = _contended_slice()

    def fake_client(payload):
        # The payload exposes the deterministic citation index.
        assert payload["citations"] == [
            {
                "n": 1,
                "source_ref": "US999",
                "stance": "contradict",
                "quote": "the device lacks the flange",
                "confidence": None,
            }
        ]
        return {
            "what_matters_now": ["priorities"],
            "decided": [],
            "still_open": ["gaps"],
            "why": "Contradicted by the prior art [1].",
        }

    out = narrate(slice_, client=fake_client)
    assert out["why"] == "Contradicted by the prior art [1]."


def test_narrate_falls_back_when_marker_out_of_range():
    slice_ = _contended_slice()

    def hallucinating_client(_payload):
        return {
            "what_matters_now": ["priorities"],
            "decided": [],
            "still_open": ["gaps"],
            "why": "Supported by a source that was never recorded [9].",
        }

    out = narrate(slice_, client=hallucinating_client)
    # The contract: citations must index the deterministic set — out-of-range
    # markers discard the narrative and fall back to the deterministic render.
    assert [w["code"] for w in out.pop("warnings")] == ["NARRATIVE_FALLBACK"]
    assert out == heuristic_narrative(slice_)
    assert "US999" in out["why"]


def test_narrate_marker_free_why_still_accepted():
    slice_ = _contended_slice()

    def free_text_client(_payload):
        return {
            "what_matters_now": ["priorities"],
            "decided": [],
            "still_open": ["gaps"],
            "why": "Grounded in the provided citations, no markers needed.",
        }

    out = narrate(slice_, client=free_text_client)
    assert out["why"] == "Grounded in the provided citations, no markers needed."


def test_narrate_citation_index_dedupes_and_orders():
    slice_ = _select(
        findings=[FindingRow("f1", "open", seq=0), FindingRow("f2", "open", seq=1)],
        provenance=[
            ProvenanceRow(claim="f1", stance="support", source_ref="S", seq=0),
            ProvenanceRow(claim="f1", stance="contradict", source_ref="S", seq=1),
            ProvenanceRow(claim="f2", stance="support", source_ref="T", seq=2),
        ],
    )
    captured = {}

    def fake_client(payload):
        captured.update(payload)
        return heuristic_narrative(slice_)

    narrate(slice_, client=fake_client)
    # (source_ref, stance, quote) triples, first occurrence wins; within a why
    # item the renderer orders contradict before support.
    assert [(c["n"], c["source_ref"], c["stance"]) for c in captured["citations"]] == [
        (1, "S", "contradict"),
        (2, "S", "support"),
        (3, "T", "support"),
    ]


def test_items_carry_codes_not_english():  # I18N-10
    from agents_memory.memory.recall import RuledOutRow

    slice_ = _select(
        findings=[
            FindingRow("缓存导致超时", "open", {"risk": "high"}, 0),
            FindingRow("回滚已完成", "decided", {}, 1),
            FindingRow("索引过期", "open", {}, 2),
        ],
        ruled_out=[RuledOutRow("网络抖动", "日志无丢包")],
        provenance=[ProvenanceRow("索引过期", "contradict", "log-1", "q", seq=0)],
    )
    items = slice_.items
    assert items["still_open"] == [
        {"summary": "缓存导致超时", "gap": "no_provenance"},
        {"summary": "索引过期", "gap": "weak_evidence"},
    ]
    assert {"summary": "网络抖动", "kind": "ruled_out", "reason": "日志无丢包"} in items["decided"]
    assert {i["summary"]: i["tags"] for i in items["what_matters_now"]}["缓存导致超时"] == [
        "risk_high"
    ]
    text = repr(items)
    assert not any(w in text for w in ("provenance recorded", "Ruled out", "risk]", "more open"))
    packed, report = pack_envelope({**heuristic_narrative(slice_), "items": items}, limit=40)
    assert report["used"] <= 40 and report["used"] > 0  # packed first, under the same budget
    assert report["dropped"]["what_matters_now"] == len(slice_.what_matters_now)
    assert packed["items"]["overflow"] == 0


def test_items_are_packed_before_their_lines():  # a client that asks for the codes keeps them
    slice_ = _select(
        findings=[FindingRow(f"open finding {i}", "open", seq=i) for i in range(3)]
        + [FindingRow("a settled conclusion", "decided", seq=3)],
        ruled_out=[RuledOutRow("dead end", "no basis")],
    )
    items = slice_.items
    # Exactly the coded items fit (the cost model: summary and reason, plus the allowance).
    limit = sum(
        len(i["summary"] + (i.get("reason") or "")) + 4
        for axis in ("what_matters_now", "still_open", "decided")
        for i in items[axis]
    )
    packed, report = pack_envelope({**heuristic_narrative(slice_), "items": items}, limit=limit)
    assert packed["items"] == items and report["dropped"]["items"] == 0
    # The lines say the same things again: they wait for what is left, here nothing.
    assert packed["still_open"] == [] and packed["decided"] == []
    assert report["dropped"]["still_open"] == 3 and report["dropped"]["decided"] == 2
    assert report["used"] == limit


def test_narrator_is_told_each_gap_as_a_code():  # the lines no longer word it in English
    slice_ = _select(
        findings=[FindingRow("finding with zero provenance", "open", seq=0)],
        provenance=[
            ProvenanceRow(
                claim="finding with zero provenance", stance="uncertain", source_ref="S", seq=0
            )
        ],
    )
    captured = {}

    def fake_client(payload):
        captured.update(payload)
        return heuristic_narrative(slice_)

    narrate(slice_, client=fake_client)
    assert captured["still_open"] == ["finding with zero provenance"]
    assert captured["items"]["still_open"] == [
        {"summary": "finding with zero provenance", "gap": "weak_evidence"}
    ]
