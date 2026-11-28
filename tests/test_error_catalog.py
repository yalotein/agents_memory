"""The one error catalog (P4-2): codes, languages, envelope shape and raise sites."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from agents_memory.auth.apikey import Identity
from agents_memory.memory.error_catalog import (
    CATALOG,
    WARNINGS,
    error_body,
    pick_lang,
    warning,
)
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.server_auth import KeyResolver

ROOT = Path(__file__).resolve().parents[1]


def _product_py(roots):
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            name = path.name
            if name.startswith("test_") or name == "conftest.py" or "_test_support" in name:
                continue
            yield path


def test_every_code_has_http_exit_and_both_languages():
    for code, row in CATALOG.items():
        assert 400 <= row["http"] <= 599 and row["exit"] in {1, 2, 3, 4, 5, 6, 7}, code
        assert row["en"] and row["hint_en"] and re.search(r"[一-鿿]", row["zh"] + row["hint_zh"]), (
            code
        )
    for code, (en, zh) in WARNINGS.items():
        assert en and re.search(r"[一-鿿]", zh), code


def test_memory_error_codes_equal_catalog():
    assert {c.value for c in MemoryErrorCode} == set(CATALOG)


def test_no_raw_http_exception_raise_sites():
    roots = [ROOT / "agents_memory/memory", ROOT / "agents_memory/platform"]
    hits = [
        f"{p}:{n.lineno}"
        for p in _product_py(roots)
        for n in ast.walk(ast.parse(p.read_text()))
        if isinstance(n, ast.Raise) and "HTTPException" in ast.unparse(n.exc or ast.Constant(None))
    ]
    assert hits == []


@pytest.mark.parametrize(
    "header,cookie,want",
    [
        ("zh-CN,zh;q=0.9", None, "zh"),
        ("en-US", "zh", "en"),
        (None, "zh", "zh"),
        (None, None, "en"),
        ("*", "zh", "zh"),
        ("fr;q=1,zh;q=0.5,en;q=0.8", None, "en"),
    ],
)
def test_pick_lang(header, cookie, want):
    assert pick_lang(header, cookie) == want


def test_error_body_shape():
    assert error_body("LAST_OWNER", "zh", request_id="r1") == {
        "error": {
            "code": "LAST_OWNER",
            "message": "团队至少需要一位所有者。",
            "message_zh": "团队至少需要一位所有者。",
            "request_id": "r1",
            "details": {},
        }
    }
    assert error_body("STORE_UNAVAILABLE")["error"]["details"] == {}
    assert (
        warning("NEAR_MATCHES", {"candidates": []})["message_zh"]
        == "无精确匹配，请查看 details.candidates。"
    )


def test_memory_error_defaults_to_catalog_text():
    err = MemoryError(code=MemoryErrorCode.LAST_OWNER, details={"team": "t"})
    assert err.message == "A team needs at least one owner."
    body = err.to_envelope("zh")["error"]
    assert body["message"] == body["message_zh"] == "团队至少需要一位所有者。" and body[
        "details"
    ] == {"team": "t"}


def test_pinned_key_other_workspace_is_closed_code():
    with pytest.raises(MemoryError) as e:
        KeyResolver(object()).resolve_workspace(
            Identity(tenant="team_" + "a" * 32, user="u"), "team_" + "b" * 32
        )
    assert e.value.code.value in {"WORKSPACE_NOT_AVAILABLE", "PINNED_KEY_NOT_ALLOWED"}


def test_validation_error_always_carries_details_fields():
    # A raise site's singular ``field`` folds into the one documented shape; other details stay.
    body = error_body(
        "VALIDATION_ERROR", details={"field": "mode", "allowed": ["api"], "profile": "p"}
    )
    assert body["error"]["details"] == {
        "profile": "p",
        "fields": [{"field": "mode", "reason": "invalid", "allowed": ["api"]}],
    }
    assert MemoryError(
        code=MemoryErrorCode.VALIDATION_ERROR, details={"field": "limit"}
    ).to_envelope()["error"]["details"] == {"fields": [{"field": "limit", "reason": "invalid"}]}
    assert error_body("NOT_FOUND", details={"field": "x"})["error"]["details"] == {"field": "x"}
