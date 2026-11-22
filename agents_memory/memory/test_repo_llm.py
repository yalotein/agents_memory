"""
Narrative layer: LLM path (mocked) + deterministic fallback + config.
"""

from __future__ import annotations

from _repo_test_support import INV, _select

from agents_memory.memory.recall import (
    FindingRow,
    ProvenanceRow,
    RuledOutRow,
    heuristic_narrative,
    load_llm_config,
    narrate,
)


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
    assert [w["code"] for w in out.pop("warnings")] == ["NARRATIVE_FALLBACK"]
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
        {
            "OPENAI_API_KEY": "sk-real-openai",
            "OPENAI_BASE_URL": "https://gw.example/v1",
            "RAGFLOW_LLM_API_KEY": "sk-or-real",
            "RAGFLOW_LLM_BASE_URL": "https://openrouter.ai/api/v1",
        }
    )
    assert both.api_key == "sk-real-openai" and both.base_url == "https://gw.example/v1"
