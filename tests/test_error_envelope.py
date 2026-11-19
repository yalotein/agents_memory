"""Regression tests for the global error envelope (CODE-06, rescue P1-5).

``error_handlers.add_error_handlers`` registers a catch-all ``Exception``
handler plus a request-id middleware, and ``app.create_app`` wires it (see
``app._wire_hardening``). An unexpected exception reaches the client as the
closed JSON envelope ``{"error": {code, message, details, timestamp,
request_id}}`` with an English message.

The handler once lazy-imported orchestrator modules that are not in this
checkout and logged a "not importable" warning on every error. Those branches
and the ``SUPABASE_*`` / ``RAGFLOW_*`` codes they fed were dead and are gone;
the tests below pin that, plus the deletion of the unwired ``unified_cache``.

Current Starlette maps an ``Exception`` handler onto ``ServerErrorMiddleware``:
it renders the envelope and then re-raises, so the tests use
``TestClient(raise_server_exceptions=False)`` to see what a real client gets.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import re
from pathlib import Path

from fastapi.testclient import TestClient

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
error_handlers = importlib.import_module(
    "extensions.custom_services.langchain_agent.error_handlers"
)
create_app = app_module.create_app


def _build_app():
    """A fresh app from the real factory plus a test-only route that always blows up."""
    app = create_app()

    @app.get("/_test_boom")
    def _boom():
        raise ValueError("unexpected failure deep in the stack")

    return app


def test_unexpected_error_returns_closed_envelope() -> None:
    """The wire response is the documented envelope, not an empty-body 500."""
    client = TestClient(_build_app(), raise_server_exceptions=False)

    response = client.get("/_test_boom")

    assert response.status_code == 500
    assert response.content, "envelope must not be an empty body"

    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], dict)
    assert error["timestamp"]
    assert error["request_id"]


def test_unexpected_error_is_english_and_logs_no_import_warning(caplog) -> None:
    client = TestClient(_build_app(), raise_server_exceptions=False)
    with caplog.at_level(logging.WARNING):
        response = client.get("/_test_boom")
    assert response.status_code == 500
    assert response.json()["error"]["message"] == "Internal server error"
    assert not [r for r in caplog.records if "not importable" in r.getMessage()]


def test_error_handlers_source_has_no_cjk_text_and_no_dead_codes() -> None:
    assert not re.search(r"[一-鿿]", Path(error_handlers.__file__).read_text())
    assert not [
        c.name for c in error_handlers.ErrorCode if c.name.startswith(("SUPABASE_", "RAGFLOW_"))
    ]


def test_unified_cache_is_deleted_and_hardening_is_wired() -> None:
    assert (
        importlib.util.find_spec("extensions.custom_services.langchain_agent.unified_cache")
        is None
    )
    assert create_app().state.wired_hardening == ["tracing", "rate_limit", "error_handlers"]
