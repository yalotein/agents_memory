"""O5-F6: the recall narrative is bounded and a model fallback is flagged."""

import json
import socket

import pytest

from agents_memory.memory import recall_llm as r
from agents_memory.memory.recall_select import SalientSlice

CFG = r.LLMConfig(base_url="http://127.0.0.1:1/v1", api_key="k", model="m")


@pytest.fixture
def free_port() -> int:
    # Local copy: the policy plugin's free_port lands with P8-1; this one shadows it harmlessly.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_body_caps_tokens_and_prompt():
    big = {"what_matters_now": ["x" * 50_000] * 20, "citations": []}
    body = r._narrate_body(CFG, big)
    assert body["max_tokens"] == 800
    assert len(body["messages"][1]["content"]) <= r.PROMPT_MAX_CHARS


def test_refused_connection_falls_back_with_warning(free_port):
    cfg = r.LLMConfig(base_url=f"http://127.0.0.1:{free_port}/v1", api_key="k", model="m")
    out = r.narrate(SalientSlice("inv-1"), config=cfg)
    assert out["what_matters_now"] and [w["code"] for w in out["warnings"]] == [
        "NARRATIVE_FALLBACK"
    ]
    assert str(free_port) not in json.dumps(out)


def test_invalid_citation_falls_back_with_warning():
    out = r.narrate(SalientSlice("inv-1"), client=lambda p: {"why": "see [99]"}, config=CFG)
    assert [w["code"] for w in out["warnings"]] == ["NARRATIVE_FALLBACK"]


def test_no_model_configured_is_not_a_fallback():
    out = r.narrate(
        SalientSlice("inv-1"), config=r.LLMConfig(base_url=None, api_key=None, model="m")
    )
    assert "warnings" not in out


def test_recall_to_dict_carries_warnings_only_when_present():
    from agents_memory.memory.repo_models import Recall

    assert "warnings" not in Recall("inv-1").to_dict()
    w = [{"code": "NARRATIVE_FALLBACK"}]
    assert Recall("inv-1", warnings=w).to_dict()["warnings"] == w
