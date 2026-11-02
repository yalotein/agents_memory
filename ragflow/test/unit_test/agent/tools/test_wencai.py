import json
import sys
from types import ModuleType

import pandas as pd
import pytest

from agent.canvas import Canvas
from agent.tools.wencai import WenCai, WenCaiParam


def _component() -> WenCai:
    canvas = Canvas(
        json.dumps({"components": {}, "history": [], "path": [], "retrieval": {"chunks": [], "doc_aggs": []}}),
        task_id="wencai-disabled-test",
    )

    def is_canceled() -> bool:
        return False

    canvas.is_canceled = is_canceled
    param = WenCaiParam()
    return WenCai(canvas, "wencai", param)


def test_nonempty_query_requires_server_cookie(monkeypatch):
    monkeypatch.delenv("WENCAI_COOKIE", raising=False)
    component = _component()

    result = component.invoke(query="商业航天")

    error = component.output("_ERROR")
    assert isinstance(error, str)
    assert "WENCAI_COOKIE" in error
    assert result == error
    assert component.output("report") == ""


@pytest.mark.parametrize(
    "cookie",
    [
        "",
        "user=u; userid=i",
        "user=; userid=i; ticket=t",
        "user=u; userid= ; ticket=t",
        "user=u; userid=i; ticket=t\r\nX-Evil: yes",
        "x" * 16385,
    ],
)
def test_invalid_cookie_fails_closed_without_provider_call(monkeypatch, cookie):
    monkeypatch.setenv("WENCAI_COOKIE", cookie)
    called = False

    def forbidden_call(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("provider must not be called")

    monkeypatch.setitem(sys.modules, "pywencai", ModuleType("pywencai"))
    sys.modules["pywencai"].get = forbidden_call
    component = _component()

    result = component.invoke(query="商业航天")

    assert "WENCAI_COOKIE" in result
    assert not called


def test_valid_cookie_uses_strict_query_without_redirects_and_formats_result(monkeypatch):
    cookie = "user=opaque-user; userid=opaque-id; ticket=opaque-ticket"
    monkeypatch.setenv("WENCAI_COOKIE", cookie)
    calls = []
    fake_module = ModuleType("pywencai")

    def get(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([{"股票": "示例", "代码": "000001"}])

    fake_module.get = get
    monkeypatch.setitem(sys.modules, "pywencai", fake_module)
    component = _component()

    result = component.invoke(query="商业航天")

    assert len(calls) == 1
    assert calls[0]["query"] == "商业航天"
    assert calls[0]["query_type"] == "stock"
    assert calls[0]["perpage"] == "10"
    assert calls[0]["cookie"] == cookie
    assert calls[0]["strict"] is True
    assert calls[0]["log"] is False
    assert calls[0]["request_params"] == {"allow_redirects": False}
    assert "示例" in result and "000001" in result
    assert cookie not in result
    assert component.output("report") == result
    assert not component.output("_ERROR")


def test_empty_provider_result_is_not_an_error(monkeypatch):
    monkeypatch.setenv("WENCAI_COOKIE", "user=u; userid=i; ticket=t")
    fake_module = ModuleType("pywencai")
    fake_module.get = lambda **kwargs: pd.DataFrame()
    monkeypatch.setitem(sys.modules, "pywencai", fake_module)
    component = _component()

    assert component.invoke(query="无匹配条件") == "No matching records."
    assert not component.output("_ERROR")


def test_provider_exception_does_not_leak_cookie_or_exception_text(monkeypatch):
    cookie = "user=opaque-user; userid=opaque-id; ticket=opaque-ticket"
    monkeypatch.setenv("WENCAI_COOKIE", cookie)
    fake_module = ModuleType("pywencai")

    def fail(**kwargs):
        raise RuntimeError(f"request failed for {cookie} https://signed.example/token")

    fake_module.get = fail
    monkeypatch.setitem(sys.modules, "pywencai", fake_module)
    component = _component()

    result = component.invoke(query="商业航天")

    assert "RuntimeError" in result
    assert cookie not in result
    assert "signed.example" not in result
    assert component.output("_ERROR") == result


def test_empty_query_remains_a_noop():
    component = _component()

    result = component.invoke(query="")

    assert result == ""
    assert component.output("report") == ""
    assert not component.output("_ERROR")
