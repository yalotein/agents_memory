"""Unit proof of the gate's narrative-path assertions (no mocks, pure functions).

``CAPTURED_LLM_WHY`` is a REAL ``why`` returned by a live OpenRouter model
(``openai/gpt-5.4-mini``) for the pharma scenario's recorded rows; the
heuristic text is rendered by the product's own ``heuristic_narrative``.
Run: ``python -m pytest scripts/ci/realuser/test_narrative.py``.
"""

from __future__ import annotations

import pytest

from extensions.memory.recall import (
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    heuristic_narrative,
    select_salient,
)
from scripts.ci.realuser import narrative as N
from scripts.ci.realuser.pharma_data import (
    CONTRADICT_QUOTE,
    EFFICACY_CLAIM,
    PAPER1,
    PAPER2,
    RULED_OUT_DIRECTION,
    SAFETY_QUESTION,
    SUPPORT_QUOTE,
)

CAPTURED_LLM_WHY = (
    "The efficacy conclusion is supported by the phase II single-arm result showing a "
    "43.5% response rate and 7.2-month median PFS [2], while the real-world multicenter "
    "report notes outcomes were “far below the single-arm phase II estimate in routine "
    "practice” [1], so the real-world gap is acknowledged. However, the specific dosing "
    "cap question tied to Grade 3 transaminase elevation lacks recorded provenance in the "
    "provided citations, so it remains open."
)

FINDINGS = [
    FindingRow(EFFICACY_CLAIM, "decided", {"risk": "high"}, 0),
    FindingRow(SAFETY_QUESTION, "open", {"risk": "medium"}, 1),
]
PROVENANCE = [
    ProvenanceRow(EFFICACY_CLAIM, "support", PAPER1, SUPPORT_QUOTE, 0.9, seq=0),
    ProvenanceRow(EFFICACY_CLAIM, "contradict", PAPER2, CONTRADICT_QUOTE, 0.85, seq=1),
]
INDEX = N.citation_index(FINDINGS, PROVENANCE)


def _heuristic_why() -> str:
    slice_ = select_salient(
        investigation_id="x",
        findings=FINDINGS,
        ruled_out=[RuledOutRow(RULED_OUT_DIRECTION)],
        provenance=PROVENANCE,
    )
    return heuristic_narrative(slice_)["why"]


def _verbatim(why: str) -> bool:
    return (
        f"support via {PAPER1}" in why
        and f"contradict via {PAPER2}" in why
        and SUPPORT_QUOTE in why
        and CONTRADICT_QUOTE in why
    )


def _ok(mode: str, why: str) -> bool:
    return N.why_ok(mode, why, verbatim=_verbatim(why), index=INDEX, wants=N.both_stances)


def test_index_numbers_contradict_first():
    assert [(c["n"], c["stance"]) for c in INDEX] == [(1, "contradict"), (2, "support")]


def test_captured_llm_why_passes_llm_and_either_but_not_heuristic():
    assert not _verbatim(CAPTURED_LLM_WHY)
    assert _ok("llm", CAPTURED_LLM_WHY)
    assert _ok("either", CAPTURED_LLM_WHY)
    assert not _ok("heuristic", CAPTURED_LLM_WHY)


def test_heuristic_why_passes_heuristic_and_either_but_not_llm():
    why = _heuristic_why()
    assert _verbatim(why)
    assert _ok("heuristic", why)
    assert _ok("either", why)
    assert not _ok("llm", why)  # llm demands [n]-cited receipts


@pytest.mark.parametrize(
    "why",
    [
        "Efficacy holds [2] but nothing else.",  # support only
        "Real-world data disagree [1] but nothing else.",  # contradict only
        "Both sides exist [1] [2] [3].",  # [3] is outside the vocabulary
        "Both sides exist with no markers at all.",
    ],
)
def test_llm_mode_rejects_unresolved_or_one_sided_markers(why):
    assert not _ok("llm", why)
    assert not _ok("either", why)


def test_apply_mode_heuristic_blanks_keys_and_llm_requires_one():
    env = {"OPENAI_API_KEY": "sk-live-looking-value-0123456789", "RAGFLOW_LLM_API_KEY": "x" * 40}
    path, line = N.apply_mode("heuristic", env)
    assert path == "heuristic" and env["OPENAI_API_KEY"] == "" and env["RAGFLOW_LLM_API_KEY"] == ""
    assert line.startswith("narrative path: heuristic")
    with pytest.raises(RuntimeError):
        N.apply_mode("llm", {"OPENAI_API_KEY": ""})
    live = {"OPENAI_API_KEY": "sk-or-v1-0123456789abcdef", "OPENAI_BASE_URL": "https://openrouter.ai/api/v1"}
    assert N.apply_mode("llm", dict(live))[0] == "llm"
    assert N.apply_mode("either", dict(live))[0] == "llm"
    assert N.apply_mode("either", {})[0] == "heuristic"


def test_mode_from_env_default_and_invalid():
    assert N.mode_from_env({}) == "either"
    assert N.mode_from_env({N.ENV: "LLM"}) == "llm"
    with pytest.raises(ValueError):
        N.mode_from_env({N.ENV: "fast"})


def test_packed_cost_counts_why_clauses_and_lists():
    env = {"what_matters_now": ["abc"], "decided": [], "still_open": ["de"], "why": "x | yy"}
    assert N.packed_cost(env) == (3 + 4) + (2 + 4) + (1 + 4) + (2 + 4) + 3
