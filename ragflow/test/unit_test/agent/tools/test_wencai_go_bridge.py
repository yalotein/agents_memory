"""Protocol and safety tests for the embedded Go-to-Python WenCai bridge."""

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

BRIDGE_PATH = Path(__file__).parents[4] / "internal" / "agent" / "tool" / "wencai_bridge.py"
SPEC = importlib.util.spec_from_file_location("wencai_go_bridge", BRIDGE_PATH)
assert SPEC is not None and SPEC.loader is not None
BRIDGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BRIDGE)


def invoke_bridge(monkeypatch, request, *, cookie="user=u; userid=i; ticket=t", provider=None):
    monkeypatch.setenv("WENCAI_COOKIE", cookie)
    monkeypatch.setattr(BRIDGE.sys, "stdin", io.StringIO(json.dumps(request)))
    output = io.StringIO()
    monkeypatch.setattr(BRIDGE, "print", lambda value: output.write(value + "\n"), raising=False)
    if provider is not None:
        monkeypatch.setitem(sys.modules, "pywencai", provider)
    assert BRIDGE.main() == 0
    return json.loads(output.getvalue())


def test_bridge_calls_locked_provider_with_safe_request_options(monkeypatch):
    calls = {}
    provider = ModuleType("pywencai")

    def get(**kwargs):
        calls.update(kwargs)
        return "screening results"

    provider.get = get
    result = invoke_bridge(
        monkeypatch,
        {"query": "科技主题基金", "query_type": "fund", "top_n": 3},
        provider=provider,
    )

    assert result == {"report": "screening results"}
    assert calls["query"] == "科技主题基金"
    assert calls["query_type"] == "fund"
    assert calls["perpage"] == "3"
    assert calls["cookie"] == "user=u; userid=i; ticket=t"
    assert calls["log"] is False
    assert calls["strict"] is True
    assert calls["request_params"] == {"allow_redirects": False}


@pytest.mark.parametrize(
    "cookie",
    ["user=u; userid=i", "user=; userid=i; ticket=t", "user=u; userid= ; ticket=t"],
)
def test_bridge_rejects_invalid_cookie_without_importing_provider(monkeypatch, cookie):
    provider = ModuleType("pywencai")
    provider.get = lambda **kwargs: (_ for _ in ()).throw(AssertionError("provider called"))
    result = invoke_bridge(
        monkeypatch,
        {"query": "query", "query_type": "stock", "top_n": 1},
        cookie=cookie,
        provider=provider,
    )
    assert result == {"error_type": "InvalidCredential"}


def test_bridge_sanitizes_provider_exception_and_bounds_report(monkeypatch):
    provider = ModuleType("pywencai")

    def fail(**kwargs):
        raise RuntimeError("sensitive cookie and https://signed.example/token")

    provider.get = fail
    failure = invoke_bridge(
        monkeypatch,
        {"query": "query", "query_type": "stock", "top_n": 1},
        provider=provider,
    )
    assert failure == {"error_type": "RuntimeError"}
    assert "sensitive" not in json.dumps(failure)
    assert "signed.example" not in json.dumps(failure)

    class Result:
        empty = False

        def head(self, count):
            assert count == 1
            return self

        def to_string(self, **kwargs):
            assert kwargs["max_rows"] == 1
            return "x" * 13_000

    provider.get = lambda **kwargs: Result()
    report = invoke_bridge(
        monkeypatch,
        {"query": "query", "query_type": "stock", "top_n": 1},
        provider=provider,
    )
    assert len(report["report"]) == BRIDGE.MAX_REPORT_LENGTH


def test_bridge_malformed_input_returns_json_error(monkeypatch):
    monkeypatch.setenv("WENCAI_COOKIE", "user=u; userid=i; ticket=t")
    monkeypatch.setattr(BRIDGE.sys, "stdin", io.StringIO("{"))
    output = io.StringIO()
    monkeypatch.setattr(BRIDGE, "print", lambda value: output.write(value + "\n"), raising=False)
    assert BRIDGE.main() == 0
    assert json.loads(output.getvalue()) == {"error_type": "JSONDecodeError"}
