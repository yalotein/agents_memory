"""Regression test for the global error envelope (M3 — error-path integrity).

``error_handlers.add_error_handlers`` registers a catch-all ``Exception``
handler plus a request-id middleware, and ``app.create_app`` wires it (see
``app._wire_hardening``). The catch-all historically lazy-imported
``langchain_agent.supabase_memory`` / ``langchain_agent.ragflow_mcp``, which are
ABSENT from this checkout — so any genuinely unexpected exception crashed the
handler with ``ModuleNotFoundError`` and the client got an empty-body 500
instead of the documented closed JSON envelope.

A note on the seam: current Starlette maps an ``Exception`` handler onto
``ServerErrorMiddleware`` (the outermost layer). It renders the handler's
response — so over-the-wire clients receive the envelope — and then re-raises
the original exception; ``TestClient(raise_server_exceptions=True)`` (the
default) therefore always surfaces the original error even in the fixed state.
The tests below use both modes deliberately:

* ``raise_server_exceptions=False`` shows the response a real client receives
  and asserts the documented envelope shape (HTTP 500, non-empty JSON body
  ``{"error": {code, message, details, timestamp, request_id}}``).
* ``raise_server_exceptions=True`` asserts the only exception that may escape
  is the original one — never ``ModuleNotFoundError`` from the absent
  orchestrator imports.

Both tests fail on the unfixed handler (``ModuleNotFoundError`` crashes the
error path) and pass once the optional imports are guarded.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")


def _build_app():
    """A fresh app from the real factory plus a test-only route that always blows up."""
    app = app_module.create_app()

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


def test_no_module_not_found_error_escapes() -> None:
    """Only the original exception may re-raise — never ModuleNotFoundError."""
    client = TestClient(_build_app())  # raise_server_exceptions=True (default)

    with pytest.raises(ValueError) as excinfo:
        client.get("/_test_boom")
    assert not isinstance(excinfo.value, ModuleNotFoundError), (
        "ModuleNotFoundError escaped the catch-all handler — the optional "
        "orchestrator imports are not guarded"
    )
