"""Docmind parser checks against layouts captured from the live API (no mocks)."""

import json
from pathlib import Path

from deepdoc.parser.docmind_parser import DocmindParser

FIX = json.loads((Path(__file__).parent / "docmind_layouts_fixture.json").read_text())


def _pages(parser):
    return parser._normalize_layouts(FIX["layouts"], FIX["pages"], 0, 10**6)


def test_layout_types_map_and_figure_urls_are_dropped():
    pages = _pages(DocmindParser("id", "secret"))
    kinds = {b["type"] for p in pages for b in p["blocks"]}
    assert kinds <= {"text", "table", "image"} and {"table", "image"} <= kinds
    assert all(b["content"] == "" for p in pages for b in p["blocks"] if b["type"] == "image")


def test_sections_carry_position_tags_in_both_shapes():
    parser = DocmindParser("id", "secret")
    pages = _pages(parser)
    raw = parser._transfer_to_sections(pages, "raw")
    typed = parser._transfer_to_sections(pages, "manual")
    assert raw and len(raw) == len(typed)
    assert all(len(s) == 2 and "@@" in (s[0] + s[1]) for s in raw)  # images carry the tag in the text
    assert all(len(s) == 3 and s[2].startswith("@@") for s in typed)
    assert parser.extract_positions(raw[0][0] + raw[0][1])


def test_page_filter_and_endpoint_cleanup():
    parser = DocmindParser("id", "secret", "https://docmind-api.cn-hangzhou.aliyuncs.com/")
    assert parser.endpoint == "docmind-api.cn-hangzhou.aliyuncs.com"
    assert parser._normalize_layouts(FIX["layouts"], FIX["pages"], 500, 900) == []


def test_missing_credentials_reported():
    ok, reason = DocmindParser().check_installation()
    assert not ok and "access key" in reason


def test_env_factory_and_suffix_wiring():
    from common.constants import DOCMIND_DEFAULT_CONFIG, DOCMIND_ENV_KEYS
    from common.parser_config_utils import normalize_layout_recognizer

    assert DOCMIND_DEFAULT_CONFIG["DOCMIND_LLM_ENHANCEMENT"] == 0
    assert set(DOCMIND_ENV_KEYS) == set(DOCMIND_DEFAULT_CONFIG)
    assert normalize_layout_recognizer("docmind-layout@Docmind@docmind") == ("Docmind", "docmind-layout@Docmind@docmind")
    factories = json.loads((Path(__file__).parents[4] / "conf/llm_factories.json").read_text())["factory_llm_infos"]
    assert any(f["name"] == "Docmind" and f["llm"][0]["model_type"] == "ocr" for f in factories)


def test_default_layout_recognizer_follows_credentials(monkeypatch):
    from common.parser_config_utils import default_layout_recognizer

    monkeypatch.delenv("DOCMIND_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("DOCMIND_ACCESS_KEY_SECRET", raising=False)
    assert default_layout_recognizer() == "DeepDOC"
    monkeypatch.setenv("DOCMIND_ACCESS_KEY_ID", "id")
    assert default_layout_recognizer() == "DeepDOC"  # secret still missing
    monkeypatch.setenv("DOCMIND_ACCESS_KEY_SECRET", "secret")
    assert default_layout_recognizer() == "Docmind"
