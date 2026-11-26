"""O5-F6: the recall narrative is bounded and a model fallback is flagged."""

import json
import socket

import pytest

from agents_memory.memory import recall_llm as r
from agents_memory.memory.recall import FindingRow, RuledOutRow, select_salient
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


def test_prompt_stays_json_when_the_codes_alone_exceed_the_cap():
    """The axes' codes (``items``) are trimmed like the lines. Left whole, they kept the prompt
    over the cap with no list left to drop, and it was cut inside an item (K:MEM-2)."""
    long = "x" * 420  # recall fetches 70 rows, and record_finding caps no summary length
    slice_ = select_salient(
        investigation_id="inv-1",
        findings=[FindingRow(f"open {i} {long}", "open", {}, i) for i in range(35)]
        + [FindingRow(f"settled {i} {long}", "decided", {}, i) for i in range(35, 70)],
        ruled_out=[RuledOutRow(f"door {i}", "no basis") for i in range(10)],
        provenance=[],
    )
    payload = r._slice_payload(slice_)
    assert len(json.dumps(payload["items"])) > r.PROMPT_MAX_CHARS
    before = json.dumps(payload, ensure_ascii=False)

    content = r._narrate_body(CFG, payload)["messages"][1]["content"]

    assert len(content) <= r.PROMPT_MAX_CHARS
    bounded = json.loads(content)  # a cut document is not JSON
    codes = {i["summary"]: i["gap"] for i in bounded["items"]["still_open"]}
    assert bounded["still_open"] and all(line in codes for line in bounded["still_open"])
    # The trim takes the copy it sends: the caller also hands slice_.items to its own client.
    assert json.dumps(payload, ensure_ascii=False) == before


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
