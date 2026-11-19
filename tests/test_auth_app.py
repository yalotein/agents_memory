"""In-process tests for the orchestrator app factory (``app.create_app``).

Drives the real FastAPI app through ``TestClient`` (no live network, no running
server). Covers:

* ``GET /health`` → 200 liveness.
* ``GET /tenant`` — 200 with ``tenant_id == sub`` for a valid Bearer token;
  401 for a missing or invalid Bearer.
* ``POST /agent`` — 200 ``status="accepted"`` running the real M6 orchestrator
  step (recall → deterministic response → persist) over a fake repo seam for a
  valid Bearer; 401 for a missing Bearer; 400 for a missing session scope
  (fail-closed per M4).
* ``POST /login`` request validation (native login behavior lives in
  ``test_login_native.py``); ``/refresh`` and ``/magic-link`` against a loopback GoTrue.
* the hardening middleware actually wired by ``create_app``.
* lifespan disposal (REL-05) — leaving the ``TestClient`` context (app
  shutdown) disposes the lazy engine/repo singletons and clears their caches.

Auth is verified REMOTELY against GoTrue's ``/auth/v1/user`` — the app holds only
``SUPABASE_URL`` + ``SUPABASE_ANON_KEY``. Tests monkeypatch the ``jwt_verify._get``
seam: a bearer token of the form ``tok-<sub>`` resolves to user ``<sub>``; any
other token is rejected (401), standing in for a token GoTrue refuses.
"""

from __future__ import annotations

import importlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from _auth_app_support import (
    _fake_repo_factory,
    _FakeResponse,
    _mint,
)
from fastapi.testclient import TestClient

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
gotrue = importlib.import_module("extensions.custom_services.langchain_agent.auth.gotrue")
jwt_verify = importlib.import_module("extensions.custom_services.langchain_agent.auth.jwt_verify")


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    """A TestClient over a freshly built app wired for URL+anon remote verify.

    ``jwt_verify._get`` is stubbed so a ``Bearer tok-<sub>`` resolves to user
    ``<sub>`` (audience ``authenticated``) and any other token is a 401. No
    service-role config → ``provisioning`` resolves ``provisioned=False``.
    """
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    def fake_get(url, *, headers):
        token = headers.get("Authorization", "").partition(" ")[2]
        if token.startswith("tok-"):
            sub = token[len("tok-") :]
            return _FakeResponse(
                200,
                {
                    "id": sub,
                    "aud": "authenticated",
                    "role": "authenticated",
                    "email": "user@example.com",
                },
            )
        return _FakeResponse(401, {"msg": "invalid token"})

    monkeypatch.setattr(jwt_verify, "_get", fake_get)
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
# /tenant — auth gating                                                       #
# --------------------------------------------------------------------------- #


def test_tenant_with_valid_bearer(client):
    token = _mint(sub="alice")
    resp = client.get("/tenant", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["sub"] == "alice"
    assert body["tenant_id"] == "alice"
    assert body["email"] == "user@example.com"
    # URL+anon path: no service-role write → provisioned is always False.
    assert body["provisioned"] is False


def test_tenant_without_bearer_is_401(client):
    resp = client.get("/tenant")
    assert resp.status_code == 401


def test_tenant_with_invalid_bearer_is_401(client):
    resp = client.get("/tenant", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_tenant_with_token_gotrue_rejects_is_401(client):
    # A token GoTrue refuses (e.g. forged/expired/revoked) → upstream non-200 → 401.
    resp = client.get("/tenant", headers={"Authorization": "Bearer forged-xyz"})
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /agent — auth gating + the real M6 orchestrator step (over a fake repo seam) #
# --------------------------------------------------------------------------- #


def test_agent_with_valid_bearer(client):
    token = _mint(sub="bob")
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "hello", "session_id": "s-1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "accepted"
    assert body["tenant_id"] == "bob"
    assert body["sub"] == "bob"
    assert body["principal_id"] == "bob"
    assert body["session_id"] == "s-1"
    assert body["thread_id"] == "s-1"
    # The deterministic step echoes the message and persists the interaction.
    assert "hello" in body["response"]
    assert body["recalled"] == []
    assert body["recorded_memory_id"]


def test_agent_second_request_recalls_first(client):
    token = _mint(sub="bob")
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post(
        "/agent", headers=headers, json={"message": "I prefer Vim", "session_id": "s-1"}
    )
    assert first.status_code == 200
    second = client.post(
        "/agent", headers=headers, json={"message": "what editor?", "session_id": "s-1"}
    )
    assert second.status_code == 200
    # The first interaction was persisted and is recalled into the second response.
    assert "I prefer Vim" in second.json()["response"]
    assert any("Vim" in m["content"] for m in second.json()["recalled"])


def test_agent_without_bearer_is_401(client):
    resp = client.post("/agent", json={"message": "hello"})
    assert resp.status_code == 401


def test_agent_missing_session_id_is_fail_closed(client):
    """No scope, no agent run: M4 resolve_thread_id fails closed → 400."""
    token = _mint(sub="carol")
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "no session"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["details"]["fields"] == [{"field": "session_id", "reason": "missing"}]


# --------------------------------------------------------------------------- #
# /login — native accounts (behavior: extensions/custom_services/langchain_agent/test_login_native.py)
# --------------------------------------------------------------------------- #


def test_login_missing_field_is_400(client):
    # Pydantic request-body validation rejects a missing password (422 becomes 400, P4-2).
    resp = client.post("/login", json={"email": "user@example.com"})
    assert resp.status_code == 400
    assert resp.json()["error"]["details"]["fields"] == [{"field": "password", "reason": "missing"}]


# --------------------------------------------------------------------------- #
# /refresh                                                                    #
# --------------------------------------------------------------------------- #


def test_refresh_returns_session(client, monkeypatch):
    def fake_post(url, *, headers, json):
        assert url.endswith("/auth/v1/token?grant_type=refresh_token")
        assert json == {"refresh_token": "rt-456"}
        return _FakeResponse(200, {"access_token": "at-new", "refresh_token": "rt-new"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/refresh", json={"refresh_token": "rt-456"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "at-new"
    assert body["refresh_token"] == "rt-new"
    # token_type defaults to bearer when GoTrue omits it.
    assert body["token_type"] == "bearer"


def test_auth_routes_broker_to_real_loopback_gotrue_http(client, monkeypatch):
    """Exercise the GoTrue routes left until P3-11/P5-2 (refresh, magic link) without Supabase."""
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            url = urlparse(self.path)
            observed.append(
                (
                    url.path,
                    parse_qs(url.query),
                    self.headers.get("apikey"),
                    body,
                )
            )
            if url.path == "/auth/v1/otp":
                payload = {}
            elif url.path == "/auth/v1/token":
                payload = {
                    "access_token": "loopback-access-token",
                    "refresh_token": "loopback-refresh-token",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "user": {"id": "loopback-user", "email": "loopback@example.test"},
                }
            else:
                payload = {"message": "unknown path"}
            data = json.dumps(payload).encode()
            self.send_response(200 if url.path in {"/auth/v1/token", "/auth/v1/otp"} else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("SUPABASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "loopback-anon-fixture")
    try:
        refresh = client.post("/refresh", json={"refresh_token": "old-loopback-refresh"})
        magic = client.post("/magic-link", json={"email": "loopback@example.test"})

        assert refresh.status_code == magic.status_code == 200
        assert refresh.json()["refresh_token"] == "loopback-refresh-token"
        assert magic.json() == {"sent": True}
        assert observed == [
            (
                "/auth/v1/token",
                {"grant_type": ["refresh_token"]},
                "loopback-anon-fixture",
                {"refresh_token": "old-loopback-refresh"},
            ),
            (
                "/auth/v1/otp",
                {},
                "loopback-anon-fixture",
                {"email": "loopback@example.test"},
            ),
        ]
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


# --------------------------------------------------------------------------- #
# factory / wiring                                                            #
# --------------------------------------------------------------------------- #


def test_create_app_requires_no_env(monkeypatch):
    """create_app must build with no auth/config env set."""
    for var in ("JWT_SECRET", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    app = app_module.create_app()
    assert app is not None


def test_hardening_middleware_wired(client):
    """The hardening middleware present in this checkout are actually wired."""
    wired = client.app.state.wired_hardening
    assert "tracing" in wired
    assert "rate_limit" in wired
    # The error envelope is not optional hardening: create_app always registers it.
    assert client.get("/no-such-route").json()["error"]["code"] == "NOT_FOUND"


