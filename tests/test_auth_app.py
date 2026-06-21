"""In-process tests for the orchestrator app factory (``app.create_app``).

Drives the real FastAPI app through ``TestClient`` (no live network, no running
server). Covers:

* ``GET /health`` → 200 liveness.
* ``GET /tenant`` — 200 with ``tenant_id == sub`` for a valid Bearer token;
  401 for a missing or invalid Bearer.
* ``POST /agent`` — 200 ``status="accepted"`` with the honest "core not wired"
  note for a valid Bearer; 401 for a missing Bearer.
* ``POST /login`` — returns the projected session payload with the GoTrue HTTP
  seam monkeypatched; an upstream auth failure renders a clean JSON error.
* the hardening middleware actually wired by ``create_app``.

The JWT is minted with PyJWT against a throwaway test secret; the audience and
algorithm match what ``jwt_verify`` enforces (``authenticated`` / HS256).
"""

from __future__ import annotations

import datetime as dt
import importlib

import jwt
import pytest
from fastapi.testclient import TestClient

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
gotrue = importlib.import_module("extensions.custom_services.langchain_agent.auth.gotrue")

TEST_SECRET = "test-jwt-secret-do-not-use-in-prod"  # noqa: S105 - test fixture only


def _mint(*, sub: str = "user-123", aud: str = "authenticated", exp_delta_seconds: int = 3600) -> str:
    """Mint a Supabase-shaped HS256 user JWT signed with the test secret."""
    now = dt.datetime.now(tz=dt.timezone.utc)
    payload = {
        "sub": sub,
        "aud": aud,
        "role": "authenticated",
        "email": "user@example.com",
        "iat": now,
        "exp": now + dt.timedelta(seconds=exp_delta_seconds),
    }
    return jwt.encode(payload, TEST_SECRET, algorithm="HS256")


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    """A TestClient over a freshly built app with the JWT secret set.

    ``SUPABASE_*`` service-role config is cleared so ``provisioning`` degrades
    to ``provisioned=False`` (no network) — the tenant mapping still resolves.
    """
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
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
    # No service-role config in this fixture → best-effort upsert is a no-op.
    assert body["provisioned"] is False


def test_tenant_without_bearer_is_401(client):
    resp = client.get("/tenant")
    assert resp.status_code == 401


def test_tenant_with_invalid_bearer_is_401(client):
    resp = client.get("/tenant", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_tenant_with_bad_signature_is_401(client):
    # Token signed with a different secret must be rejected.
    now = dt.datetime.now(tz=dt.timezone.utc)
    forged = jwt.encode(
        {"sub": "mallory", "aud": "authenticated", "exp": now + dt.timedelta(hours=1)},
        "a-totally-different-secret",
        algorithm="HS256",
    )
    resp = client.get("/tenant", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /agent — auth gating + honest "not wired" contract                          #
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
    assert body["session_id"] == "s-1"
    assert body["echo"] == "hello"
    # Honest: this checkout does not run an agent.
    assert "not wired" in body["note"]


def test_agent_without_bearer_is_401(client):
    resp = client.post("/agent", json={"message": "hello"})
    assert resp.status_code == 401


def test_agent_session_id_optional(client):
    token = _mint(sub="carol")
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "no session"},
    )
    assert resp.status_code == 200
    assert resp.json()["session_id"] is None


# --------------------------------------------------------------------------- #
# /login — GoTrue brokering (HTTP seam monkeypatched)                         #
# --------------------------------------------------------------------------- #


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_login_returns_session(client, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    captured = {}

    def fake_post(url, *, headers, json):
        captured["url"] = url
        captured["json"] = json
        return _FakeResponse(
            200,
            {
                "access_token": "at-123",
                "refresh_token": "rt-456",
                "token_type": "bearer",
                "expires_in": 3600,
                "user": {"id": "user-123", "email": "user@example.com"},
            },
        )

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/login", json={"email": "user@example.com", "password": "hunter2"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "at-123"
    assert body["refresh_token"] == "rt-456"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert body["user"]["id"] == "user-123"
    # The route really brokered the password grant to GoTrue.
    assert captured["url"].endswith("/auth/v1/token?grant_type=password")
    assert captured["json"] == {"email": "user@example.com", "password": "hunter2"}


def test_login_bad_credentials_clean_401(client, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    def fake_post(url, *, headers, json):
        return _FakeResponse(400, {"error_description": "Invalid login credentials"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/login", json={"email": "user@example.com", "password": "wrong"})
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["status"] == 401
    assert "Invalid login credentials" in body["error"]["message"]


def test_login_missing_field_is_422(client):
    # Pydantic request-body validation rejects a missing password.
    resp = client.post("/login", json={"email": "user@example.com"})
    assert resp.status_code == 422


# --------------------------------------------------------------------------- #
# /refresh                                                                    #
# --------------------------------------------------------------------------- #


def test_refresh_returns_session(client, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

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
    # All three hardening modules are present in this snapshot.
    assert "tracing" in wired
    assert "rate_limit" in wired
    assert "error_handlers" in wired
