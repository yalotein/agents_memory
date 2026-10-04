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


# --- robustness, limits and cost (real SDK errors, real Docmind where noted) ---

import io
import logging
import re
import socket
import threading

import pytest
import requests
from pypdf import PdfWriter

from deepdoc.parser import docmind_parser as dm
from deepdoc.parser.docmind_parser import DocmindLimitError

SECRETS = Path(__file__).parents[5] / "secrets.env"
ATTN = Path("/tmp/attn.pdf")  # 15-page public paper (arxiv.org/pdf/1706.03762)


def _blank_pdf(pages: int) -> bytes:
    w, buf = PdfWriter(), io.BytesIO()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    w.write(buf)
    return buf.getvalue()


def _docmind_online() -> bool:
    try:
        socket.create_connection((dm.DEFAULT_ENDPOINT, 443), timeout=5).close()
        return True
    except OSError:
        return False


def _live_keys() -> tuple[str, str]:
    """Read the Docmind keys straight from secrets.env (never printed)."""
    vals = {}
    if SECRETS.exists():
        for line in SECRETS.read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k in ("DOCMIND_ACCESS_KEY_ID", "DOCMIND_ACCESS_KEY_SECRET") and v:
                vals[k] = v
    if len(vals) < 2 or not ATTN.exists() or not _docmind_online():
        pytest.skip("needs Docmind keys in secrets.env, /tmp/attn.pdf and network")
    return vals["DOCMIND_ACCESS_KEY_ID"], vals["DOCMIND_ACCESS_KEY_SECRET"]


def test_size_and_page_guards_raise_before_any_job():
    before = DocmindParser.jobs_submitted
    small = _blank_pdf(2)
    with pytest.raises(DocmindLimitError, match="DOCMIND_MAX_PAGES=1"):
        DocmindParser("id", "secret", max_pages=1).parse_pdf("a.pdf", binary=small)
    with pytest.raises(DocmindLimitError, match="DOCMIND_MAX_MB"):
        DocmindParser("id", "secret", max_mb=0.0001).parse_pdf("a.pdf", binary=small)
    assert DocmindParser.jobs_submitted == before
    assert issubclass(DocmindLimitError, RuntimeError)


def test_limit_env_keys_are_not_stored_in_provider_config():
    # Since 2026-10-04 the DOCMIND_MAX_MB/DOCMIND_MAX_PAGES operator knobs are
    # env-only: the provider config never stores copies (stale copies minted
    # duplicate instance rows). The parser defaults live in DocmindParser.
    from common.constants import DOCMIND_DEFAULT_CONFIG, DOCMIND_ENV_KEYS

    assert not {"DOCMIND_MAX_MB", "DOCMIND_MAX_PAGES"} & set(DOCMIND_ENV_KEYS)
    assert not {"DOCMIND_MAX_MB", "DOCMIND_MAX_PAGES"} & set(DOCMIND_DEFAULT_CONFIG)


def test_transient_network_error_is_retried_three_times(monkeypatch, caplog):
    monkeypatch.setattr(dm, "BACKOFF", 0.01)
    parser = DocmindParser("id", "secret")

    def refused():  # a real connection failure: nothing listens on port 9
        requests.get("http://127.0.0.1:9", proxies={}, timeout=2)

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError, match="Docmind submit failed"):
        parser._call("submit", refused)
    assert sum("retrying" in r.getMessage() for r in caplog.records) == 2  # 3 tries total


def test_redaction_strips_keys_and_signed_url_queries():
    parser = DocmindParser("LTAIsecretidvalue", "topsecretvalue")
    text = parser._redact("bad LTAIsecretidvalue/topsecretvalue at https://oss.example.com/a.png?Expires=1&Signature=abc%2Fdef.")
    assert "LTAIsecretidvalue" not in text and "topsecretvalue" not in text
    assert "Signature" not in text and "https://oss.example.com/a.png" in text


def test_bad_key_gives_clear_auth_error_without_leaking_it():
    if not _docmind_online():
        pytest.skip("Docmind endpoint unreachable")
    bad_id, bad_secret = "LTAIbadbadbad0000000", "badbadbadbadbadbadbadbadbad00"
    before = DocmindParser.jobs_submitted
    with pytest.raises(RuntimeError) as exc:
        DocmindParser(bad_id, bad_secret).parse_pdf("bad.pdf", binary=_blank_pdf(1) + b"\n%bad-key-test")
    msg = str(exc.value)
    assert "authentication failed" in msg and "DOCMIND_ACCESS_KEY" in msg
    assert bad_id not in msg and bad_secret not in msg and "Signature=" not in msg
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    assert DocmindParser.jobs_submitted == before + 1  # one attempt, not retried: auth errors are final


def test_concurrent_page_range_tasks_share_one_job():
    key_id, key_secret = _live_keys()
    pdf = ATTN.read_bytes()
    with dm._LOCK:
        dm._CACHE.clear()
    for f in dm._DISK.glob("*.json") if dm._DISK.exists() else []:
        f.unlink()
    out, errs = {}, []

    def task(name, lo, hi):
        try:
            out[name] = DocmindParser(key_id, key_secret).parse_pdf("attn.pdf", binary=pdf, from_page=lo, to_page=hi)[0]
        except Exception as e:  # surfaced below
            errs.append(e)

    before = DocmindParser.jobs_submitted
    threads = [threading.Thread(target=task, args=a) for a in (("a", 0, 12), ("b", 12, 15))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs, errs
    assert DocmindParser.jobs_submitted == before + 1  # two concurrent tasks, ONE Docmind job
    task("whole", 0, dm.MAXIMUM_PAGE_NUMBER)
    assert not errs, errs
    assert DocmindParser.jobs_submitted == before + 1  # the whole-document call is served from the cache
    assert out["a"] and out["b"]
    # placeholder labels "image N" count per task (the position tag keeps each unique), so compare without N
    norm = lambda secs: [(re.sub(r"^image \d+", "image", t), *rest) for t, *rest in secs]  # noqa: E731
    assert norm(out["a"] + out["b"]) == norm(out["whole"])
    # a second process would find the cache on disk; the file is private and holds no signed URLs
    files = list(dm._DISK.glob("*.json"))
    assert files and all(oct(f.stat().st_mode & 0o777) == "0o600" for f in files)
    assert "Signature=" not in "".join(f.read_text() for f in files)


def test_limit_env_overrides_the_stored_instance_default(monkeypatch):
    from rag.llm.ocr_model import DocmindOcrModel

    stored = json.dumps({"DOCMIND_ACCESS_KEY_ID": "id", "DOCMIND_ACCESS_KEY_SECRET": "s", "DOCMIND_MAX_PAGES": 1000, "DOCMIND_MAX_MB": 100})
    assert DocmindOcrModel(stored, "docmind-layout").max_pages == 1000
    monkeypatch.setenv("DOCMIND_MAX_PAGES", "5")
    monkeypatch.setenv("DOCMIND_MAX_MB", "7")
    m = DocmindOcrModel(stored, "docmind-layout")
    assert (m.max_pages, m.max_mb) == (5, 7.0)  # a stored default must not hide the operator's env knob


def test_expired_upload_policy_is_transient_not_an_auth_failure():
    # Seen live: a slow upload outlives the one-shot OSS policy; a retry fetches a fresh one.
    err = DocmindParser("id", "secret")._failure(
        "submit", "AccessDenied", 403, "Error: AccessDenied Invalid according to Policy: Policy expired."
    )
    assert getattr(err, "transient", False) is True
    assert "authentication failed" not in str(err) and "Policy expired" in str(err)
    still_auth = DocmindParser("id", "secret")._failure("submit", "InvalidAccessKeyId.NotFound", 403, "bad key")
    assert not getattr(still_auth, "transient", False) and "authentication failed" in str(still_auth)
