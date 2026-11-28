"""Regression tests for the global error envelope (CODE-06, rescue P1-5, P4-2).

``error_handlers.add_error_handlers`` registers the one handler set plus a
request-id middleware, and ``app.create_app`` always calls it. An unexpected
exception reaches the client as the catalog envelope ``{"error": {code,
message, message_zh, request_id, details}}``.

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

from agents_memory.memory.errors import MemoryError

app_module = importlib.import_module("agents_memory.platform.app")
error_handlers = importlib.import_module("agents_memory.platform.error_handlers")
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
    assert error["message_zh"] == "服务器出错。"
    assert error["request_id"] == response.headers["x-request-id"]


def test_route_code_sees_the_request_id_it_answers_with() -> None:
    """A sync route (threadpool) reads the id the response carries, so its log lines can name it."""
    from agents_memory.memory.errors import REQUEST_ID

    app = create_app()

    @app.get("/_test_rid")
    def _rid():
        return {"rid": REQUEST_ID.get()}

    response = TestClient(app).get("/_test_rid")
    assert response.json()["rid"] == response.headers["x-request-id"] != "-"
    assert REQUEST_ID.get() == "-"  # reset once the request is done


def test_a_well_formed_inbound_request_id_names_the_request() -> None:
    """The gateway sends its own id, so a fault the platform logs names the id the caller got back;
    anything else is replaced and never reaches a log line."""
    from agents_memory.memory.errors import REQUEST_ID

    app = create_app()

    @app.get("/_test_rid")
    def _rid():
        return {"rid": REQUEST_ID.get()}

    client, sent = TestClient(app), "0b6f2b1e-8a43-4a51-9a3c-2f1d5c6e7a80"
    response = client.get("/_test_rid", headers={"X-Request-ID": sent})
    assert response.json()["rid"] == response.headers["x-request-id"] == sent
    for bad in ("x\nmodel profile failed after retry", sent.upper(), "{" + sent + "}"):
        response = client.get("/_test_rid", headers={"X-Request-ID": bad})
        assert response.json()["rid"] == response.headers["x-request-id"] != bad


def test_an_in_process_tool_call_gets_its_own_request_id() -> None:
    """stdio MCP and local ``am`` have no HTTP middleware: _guard names the call, then resets."""
    from agents_memory.auth.apikey import Identity
    from agents_memory.memory.errors import REQUEST_ID
    from agents_memory.memory.server_auth import _guard, acting_as

    class Resolver:
        def resolve_workspace(self, identity, workspace_id):
            return identity

    seen = []
    with acting_as(Identity(tenant="u1", user="u1")):
        _guard(Resolver(), lambda identity: seen.append(REQUEST_ID.get()) or {})
        _guard(Resolver(), lambda identity: seen.append(REQUEST_ID.get()) or {})
    assert "-" not in seen and seen[0] != seen[1] and REQUEST_ID.get() == "-"


def test_unexpected_error_is_english_and_logs_no_import_warning(caplog) -> None:
    client = TestClient(_build_app(), raise_server_exceptions=False)
    with caplog.at_level(logging.WARNING):
        response = client.get("/_test_boom")
    assert response.status_code == 500
    assert response.json()["error"]["message"] == "Something went wrong on the server."
    assert "unexpected failure" not in response.text
    assert not [r for r in caplog.records if "not importable" in r.getMessage()]


def test_error_handlers_source_has_no_cjk_text() -> None:
    # The only Chinese error text lives in agents_memory/memory/error_catalog.py.
    assert not re.search(r"[一-鿿]", Path(error_handlers.__file__).read_text())


def test_unified_cache_is_deleted_and_hardening_is_wired() -> None:
    assert importlib.util.find_spec("agents_memory.platform.unified_cache") is None
    app = create_app()
    assert app.state.wired_hardening == ["tracing", "rate_limit"]
    assert MemoryError in app.exception_handlers


# --------------------------------------------------------------------------- #
# P4-2: one catalog envelope on the platform HTTP surface (real QA Postgres)  #
# --------------------------------------------------------------------------- #

import uuid as _uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _repo_test_support import _OWNER_URL

from agents_memory.memory import accounts, keymint
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None
requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delattr("agents_memory.platform.app._db_engine._engine", raising=False)
    return TestClient(create_app())


@pytest.fixture
def account():
    engine = sa.create_engine(_OWNER_URL, connect_args={"connect_timeout": 5})  # seeds bypass RLS
    with engine.begin() as conn:
        email = f"envelope-{_uuid.uuid4().hex[:10]}@example.com"
        user = accounts.create_account(conn, email=email, password="pw-0123456789")
        key, _ = keymint.mint_key(
            conn, sub=user["user_id"], tenant=user["user_id"], user=user["user_id"]
        )
    yield SimpleNamespace(
        email=email, user_id=user["user_id"], headers={"Authorization": f"Bearer {key}"}
    )
    with engine.begin() as conn:
        conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE sub = :u"), {"u": user["user_id"]}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.accounts WHERE user_id = :u"), {"u": user["user_id"]}
        )
    engine.dispose()


@pytest.fixture
def rate_limited_client(monkeypatch):
    rate_limit = importlib.import_module("agents_memory.platform.rate_limit")
    original = rate_limit.MiddlewareConfig
    monkeypatch.setattr(rate_limit, "MiddlewareConfig", lambda: original(ip_limit_per_minute=1))
    return TestClient(create_app())


@requires_db
def test_validation_is_400_with_fields_and_no_values(client, account):
    r = client.post("/am/v1/teams", json={"name": {"k": "SECRET-123"}}, headers=account.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (
        r.json()["error"]["details"]["fields"][0]["field"] == "name" and "SECRET-123" not in r.text
    )


@requires_db
def test_wrong_password_is_401_invalid_credentials(client, account):
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": "wrong-password-1"}
    )
    assert (
        r.status_code == 401
        and r.json()["error"]["code"] == "INVALID_CREDENTIALS"
        and account.email not in r.text
    )


def test_zh_accept_language_401(client):
    r = client.get("/am/v1/teams/team_x/members", headers={"Accept-Language": "zh"})
    body = r.json()["error"]
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert body["message"] == body["message_zh"] == "需要登录，或访问密钥无效。"
    assert body["request_id"] == r.headers["x-request-id"]


def test_rate_limited_code(rate_limited_client):  # ip limit 1/min
    rate_limited_client.get("/no-such-route")  # /health is exempt from limits since MCQ-01
    r = rate_limited_client.get("/no-such-route")
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert "legacy_code" not in r.json()["error"]["details"]
    assert r.json()["error"]["request_id"] == r.headers["x-request-id"]


def test_unknown_route_and_method_keep_404_and_405(client):
    assert client.get("/no-such-route").json()["error"]["details"] == {"object": "route"}
    r = client.delete("/health")
    assert r.status_code == 405 and r.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_only_connectivity_db_errors_are_store_unavailable():
    import sqlalchemy as sa

    from agents_memory.platform.error_handlers import classify

    dead = sa.exc.OperationalError("SELECT 1", {}, Exception("connection refused"))
    bad = sa.exc.DataError("SELECT 1", {}, Exception("invalid input syntax for type uuid"))
    assert classify(dead)[0] == "STORE_UNAVAILABLE" and classify(bad)[0] == "INTERNAL_ERROR"
