"""Unit tests for the orchestrator auth library (no live network).

Covers:

* ``jwt_verify.verify_token`` — REMOTE verification via GoTrue's
  ``/auth/v1/user`` (the ``jwt_verify._get`` seam is monkeypatched). Accepts a
  200 user (returns ``sub``); rejects non-200 (bad/expired/revoked), missing
  token, wrong audience, missing-config (500), and upstream-unreachable (502).
* ``jwt_verify.require_user`` — extracts the Bearer credential and raises
  ``HTTPException(401)`` on missing/garbage, both directly and through a real
  FastAPI ``TestClient``.
* ``gotrue.password_login`` / ``refresh`` — parse a mocked 200 session; raise
  ``AuthError`` on non-200 (HTTP seam monkeypatched).
* ``provisioning.tenant_for`` — ``tenant_id == sub`` and ``provisioned=False``
  (server-side provisioning is disabled on the URL+anon path).
"""

from __future__ import annotations

import importlib

import pytest

jwt_verify = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.jwt_verify"
)
gotrue = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.gotrue"
)
provisioning = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.provisioning"
)

AuthError = jwt_verify.AuthError


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _user(sub: str = "user-123", *, aud: str = "authenticated", email: str = "user@example.com") -> dict:
    """A GoTrue ``/auth/v1/user`` response body."""
    return {"id": sub, "aud": aud, "email": email, "role": "authenticated"}


def _install_get(monkeypatch, *, token_map: dict, default_status: int = 401):
    """Monkeypatch ``jwt_verify._get`` to resolve known tokens to 200 users.

    ``token_map`` maps a bearer-token string → user dict (returned as 200). Any
    other token returns ``default_status`` with a generic error body.
    """

    def fake_get(url, *, headers):
        assert url.endswith("/auth/v1/user")
        token = headers.get("Authorization", "").partition(" ")[2]
        if token in token_map:
            return _FakeResponse(200, token_map[token])
        return _FakeResponse(default_status, {"msg": "invalid token"})

    monkeypatch.setattr(jwt_verify, "_get", fake_get)


def _set_creds(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)


# --------------------------------------------------------------------------- #
# verify_token (remote /auth/v1/user)                                         #
# --------------------------------------------------------------------------- #


def test_verify_token_accepts_valid(monkeypatch):
    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={"good": _user(sub="alice")})

    claims = jwt_verify.verify_token("good")

    assert claims["sub"] == "alice"
    assert claims["aud"] == "authenticated"
    assert claims["email"] == "user@example.com"


def test_verify_token_respects_aud_override(monkeypatch):
    _set_creds(monkeypatch)
    monkeypatch.setenv("SUPABASE_JWT_AUD", "custom-aud")
    _install_get(
        monkeypatch,
        token_map={
            "custom": _user(aud="custom-aud"),
            "default": _user(aud="authenticated"),
        },
    )

    claims = jwt_verify.verify_token("custom")
    assert claims["sub"] == "user-123"

    # A user for the default audience must now be rejected.
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token("default")
    assert exc.value.status_code == 401


def test_verify_token_rejects_non_200(monkeypatch):
    # GoTrue rejects bad/expired/revoked/forged tokens with a non-200; the
    # exact failure mode (signature, exp, aud) is GoTrue's job now.
    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={})  # every token → 401
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token("anything")
    assert exc.value.status_code == 401


def test_verify_token_rejects_missing_token(monkeypatch):
    _set_creds(monkeypatch)
    # Empty / non-string never hits the network.
    with pytest.raises(AuthError):
        jwt_verify.verify_token("")
    with pytest.raises(AuthError):
        jwt_verify.verify_token(None)  # type: ignore[arg-type]


def test_verify_token_requires_config(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token("some-token")
    # 503 (not 500): the JWT auth BACKEND is simply not provisioned — the
    # sk_am_ Postgres path may still be fully operational.
    assert exc.value.status_code == 503


def test_verify_token_upstream_unreachable_is_502(monkeypatch):
    import httpx

    _set_creds(monkeypatch)

    def boom(url, *, headers):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(jwt_verify, "_get", boom)
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token("token")
    assert exc.value.status_code == 502


def test_verify_token_requires_sub(monkeypatch):
    _set_creds(monkeypatch)
    # 200 but the user has no id → no tenant identity.
    _install_get(monkeypatch, token_map={"noid": {"aud": "authenticated"}})
    with pytest.raises(AuthError):
        jwt_verify.verify_token("noid")


# --------------------------------------------------------------------------- #
# require_user (FastAPI dependency)                                           #
# --------------------------------------------------------------------------- #


def test_require_user_accepts_bearer(monkeypatch):
    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={"bob-token": _user(sub="bob")})
    claims = jwt_verify.require_user("Bearer bob-token")
    assert claims["sub"] == "bob"


def test_require_user_bearer_case_insensitive(monkeypatch):
    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={"carol-token": _user(sub="carol")})
    claims = jwt_verify.require_user("bEaReR carol-token")
    assert claims["sub"] == "carol"


def test_require_user_missing_header_raises_401():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        jwt_verify.require_user(None)
    assert exc.value.status_code == 401


def test_require_user_garbage_raises_401(monkeypatch):
    from fastapi import HTTPException

    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={})  # any token → 401

    # Wrong scheme (never hits the network).
    with pytest.raises(HTTPException) as exc1:
        jwt_verify.require_user("Basic abc123")
    assert exc1.value.status_code == 401

    # Bearer scheme but a token GoTrue rejects.
    with pytest.raises(HTTPException) as exc2:
        jwt_verify.require_user("Bearer not-a-jwt")
    assert exc2.value.status_code == 401

    # Empty credential after Bearer.
    with pytest.raises(HTTPException) as exc3:
        jwt_verify.require_user("Bearer ")
    assert exc3.value.status_code == 401


def test_require_user_via_fastapi_testclient(monkeypatch):
    """End-to-end through a real FastAPI app + TestClient."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    _set_creds(monkeypatch)
    _install_get(monkeypatch, token_map={"dave-token": _user(sub="dave")})

    app = FastAPI()

    @app.get("/me")
    def me(user: dict = Depends(jwt_verify.require_user)):
        return {"sub": user["sub"]}

    client = TestClient(app)

    # No header → 401.
    assert client.get("/me").status_code == 401

    # Garbage (GoTrue rejects) → 401.
    assert client.get("/me", headers={"Authorization": "Bearer junk"}).status_code == 401

    # Valid token → 200 and correct sub.
    ok = client.get("/me", headers={"Authorization": "Bearer dave-token"})
    assert ok.status_code == 200
    assert ok.json() == {"sub": "dave"}


# --------------------------------------------------------------------------- #
# gotrue (HTTP seam monkeypatched)                                           #
# --------------------------------------------------------------------------- #


def test_password_login_returns_session(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    captured = {}

    def fake_post(url, *, headers, json):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse(
            200,
            {
                "access_token": "at-123",
                "refresh_token": "rt-456",
                "expires_in": 3600,
                "user": {"id": "user-123"},
            },
        )

    monkeypatch.setattr(gotrue, "_post", fake_post)

    session = gotrue.password_login("user@example.com", "hunter2")

    assert session["access_token"] == "at-123"
    assert session["refresh_token"] == "rt-456"
    assert captured["url"] == "https://supa.example/auth/v1/token?grant_type=password"
    assert captured["headers"]["apikey"] == "anon-key"
    assert captured["json"] == {"email": "user@example.com", "password": "hunter2"}


def test_password_login_raises_on_non_200(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    def fake_post(url, *, headers, json):
        return _FakeResponse(400, {"error_description": "Invalid login credentials"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    with pytest.raises(AuthError) as exc:
        gotrue.password_login("user@example.com", "wrong")
    assert exc.value.status_code == 401
    assert "Invalid login credentials" in exc.value.detail


def test_password_login_maps_5xx(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    def fake_post(url, *, headers, json):
        return _FakeResponse(503, {"msg": "down"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    with pytest.raises(AuthError) as exc:
        gotrue.password_login("a@b.c", "x")
    assert exc.value.status_code == 503


def test_refresh_returns_session(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")

    captured = {}

    def fake_post(url, *, headers, json):
        captured["url"] = url
        captured["json"] = json
        return _FakeResponse(200, {"access_token": "at-new", "refresh_token": "rt-new"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    session = gotrue.refresh("rt-456")
    assert session["access_token"] == "at-new"
    assert captured["url"] == "https://supa.example/auth/v1/token?grant_type=refresh_token"
    assert captured["json"] == {"refresh_token": "rt-456"}


def test_gotrue_requires_url_config(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
    with pytest.raises(AuthError) as exc:
        gotrue.password_login("a@b.c", "x")
    assert exc.value.status_code == 500


# --------------------------------------------------------------------------- #
# provisioning                                                                #
# --------------------------------------------------------------------------- #


def test_tenant_for_resolves_and_is_unprovisioned(monkeypatch):
    # No service-role anywhere; provisioning is disabled on the URL+anon path.
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    rec = provisioning.tenant_for(
        {"sub": "user-xyz", "email": "x@y.z", "aud": "authenticated"}
    )
    assert rec["sub"] == "user-xyz"
    assert rec["tenant_id"] == "user-xyz"
    assert rec["email"] == "x@y.z"
    assert rec["provisioned"] is False


def test_tenant_for_missing_sub_raises():
    with pytest.raises(ValueError):
        provisioning.tenant_for({"email": "x@y.z"})
