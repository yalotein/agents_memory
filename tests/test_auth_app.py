"""In-process tests for the orchestrator app factory (``app.create_app``).

Drives the real FastAPI app through ``TestClient`` (no live network, no running
server). Covers:

* ``GET /health`` → 200 liveness.
* ``GET /am/v1/me`` — 200 with ``user_id == sub`` for a valid Bearer token;
  401 for a missing or invalid Bearer.
* ``POST /am/v1/agent/messages`` — 200 running the real M6 orchestrator
  step (recall → deterministic response → persist) over a fake repo seam for a
  valid Bearer; 401 for a missing Bearer; 400 for a missing thread scope
  (fail-closed per M4).
* ``POST /am/v1/auth/session`` request validation (native login behavior lives in
  ``test_login_native.py``).
* the hardening middleware actually wired by ``create_app``.

The native session lookup is stubbed (``live_principal._resolve_session``): a
bearer ``ams_tok-<sub>`` resolves to account ``<sub>``; any other token is a 401.
"""

from __future__ import annotations

import importlib

import pytest
from _auth_app_support import _fake_repo_factory, _fake_session, _mint
from fastapi.testclient import TestClient

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
live_principal = importlib.import_module("extensions.custom_services.langchain_agent.auth.live_principal")


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    """A TestClient over a freshly built app with the session lookup stubbed."""
    monkeypatch.setattr(live_principal, "_resolve_session", _fake_session)
    monkeypatch.setattr(app_module, "_memory_repo", _fake_repo_factory())
    return TestClient(app_module.create_app())


# --------------------------------------------------------------------------- #
# health                                                                      #
# --------------------------------------------------------------------------- #


def test_health_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == app_module.SERVICE_NAME


# --------------------------------------------------------------------------- #
# /am/v1/me — auth gating                                                      #
# --------------------------------------------------------------------------- #


def test_tenant_with_valid_bearer(client):
    token = _mint(sub="alice")
    resp = client.get("/am/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "alice"
    assert body["email"] == "user@example.com"
    assert body["auth_method"] == "session"


def test_tenant_without_bearer_is_401(client):
    resp = client.get("/am/v1/me")
    assert resp.status_code == 401


def test_tenant_with_invalid_bearer_is_401(client):
    resp = client.get("/am/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_tenant_with_unknown_session_is_401(client):
    # A session token Postgres does not know (forged, expired or revoked) → 401.
    resp = client.get("/am/v1/me", headers={"Authorization": "Bearer ams_forged-xyz"})
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /am/v1/agent/messages — auth gating + the real M6 step (fake repo seam)     #
# --------------------------------------------------------------------------- #


def test_agent_with_valid_bearer(client):
    token = _mint(sub="bob")
    resp = client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "hello", "thread_id": "s-1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["workspace_id"] == "bob"
    assert body["thread_id"] == "s-1"
    # The deterministic step echoes the message and persists the interaction.
    assert "hello" in body["reply"]
    assert body["recalled"] == []
    assert body["memory_id"]


def test_agent_second_request_recalls_first(client):
    token = _mint(sub="bob")
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post(
        "/am/v1/agent/messages", headers=headers, json={"message": "I prefer Vim", "thread_id": "s-1"}
    )
    assert first.status_code == 200
    second = client.post(
        "/am/v1/agent/messages", headers=headers, json={"message": "what editor?", "thread_id": "s-1"}
    )
    assert second.status_code == 200
    # The first interaction was persisted and is recalled into the second response.
    assert "I prefer Vim" in second.json()["reply"]
    assert any("Vim" in m["content"] for m in second.json()["recalled"])


def test_agent_without_bearer_is_401(client):
    resp = client.post("/am/v1/agent/messages", json={"message": "hello", "thread_id": "s-1"})
    assert resp.status_code == 401


def test_agent_missing_thread_id_is_fail_closed(client):
    """No scope, no agent run: M4 resolve_thread_id fails closed → 400."""
    token = _mint(sub="carol")
    resp = client.post(
        "/am/v1/agent/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "no session"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["details"]["fields"][0]["field"] == "thread_id"


# --------------------------------------------------------------------------- #
# /am/v1/auth/session — native accounts (behavior: extensions/custom_services/langchain_agent/test_login_native.py)
# --------------------------------------------------------------------------- #


def test_login_missing_field_is_400(client):
    # Pydantic request-body validation rejects a missing password (422 becomes 400, P4-2).
    resp = client.post("/am/v1/auth/session", json={"email": "user@example.com"})
    assert resp.status_code == 400
    assert resp.json()["error"]["details"]["fields"] == [{"field": "password", "reason": "missing"}]


# --------------------------------------------------------------------------- #
# factory / wiring                                                            #
# --------------------------------------------------------------------------- #


def test_create_app_requires_no_env(monkeypatch):
    """create_app must build with no auth/config env set."""
    monkeypatch.delenv("AGENTS_MEMORY_DSN", raising=False)
    app = app_module.create_app()
    assert app is not None


def test_hardening_middleware_wired(client):
    """The hardening middleware present in this checkout are actually wired."""
    wired = client.app.state.wired_hardening
    assert "tracing" in wired
    assert "rate_limit" in wired
    # The error envelope is not optional hardening: create_app always registers it.
    assert client.get("/no-such-route").json()["error"]["code"] == "NOT_FOUND"


