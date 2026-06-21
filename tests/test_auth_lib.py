"""Unit tests for the orchestrator auth library (no live network).

Covers:

* ``jwt_verify.verify_token`` — accepts a valid HS256 token (returns ``sub``);
  rejects bad signature / expired / wrong audience / malformed / missing-secret.
* ``jwt_verify.require_user`` — extracts the Bearer credential and raises
  ``HTTPException(401)`` on missing/garbage, both directly and through a real
  FastAPI ``TestClient``.
* ``gotrue.password_login`` / ``refresh`` — parse a mocked 200 session; raise
  ``AuthError`` on non-200 (HTTP seam monkeypatched).
* ``provisioning.tenant_for`` — ``tenant_id == sub`` and ``provisioned=False``
  when service-role config is absent; upsert seam exercised when configured.
"""

from __future__ import annotations

import datetime as dt
import importlib

import jwt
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

TEST_SECRET = "test-jwt-secret-do-not-use-in-prod"  # noqa: S105 - test fixture only


def _now() -> dt.datetime:
    return dt.datetime.now(tz=dt.timezone.utc)


def _mint(
    *,
    secret: str = TEST_SECRET,
    sub: str = "user-123",
    aud: str = "authenticated",
    exp_delta_seconds: int = 3600,
    algorithm: str = "HS256",
    extra: dict | None = None,
) -> str:
    """Mint a Supabase-shaped user JWT for tests."""
    now = _now()
    payload = {
        "sub": sub,
        "aud": aud,
        "role": "authenticated",
        "email": "user@example.com",
        "iat": now,
        "exp": now + dt.timedelta(seconds=exp_delta_seconds),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, secret, algorithm=algorithm)


# --------------------------------------------------------------------------- #
# verify_token                                                                #
# --------------------------------------------------------------------------- #


def test_verify_token_accepts_valid(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)

    claims = jwt_verify.verify_token(_mint(sub="alice"))

    assert claims["sub"] == "alice"
    assert claims["aud"] == "authenticated"
    assert claims["email"] == "user@example.com"


def test_verify_token_respects_aud_override(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.setenv("SUPABASE_JWT_AUD", "custom-aud")

    claims = jwt_verify.verify_token(_mint(aud="custom-aud"))
    assert claims["sub"] == "user-123"

    # A token for the default audience must now be rejected.
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token(_mint(aud="authenticated"))
    assert exc.value.status_code == 401


def test_verify_token_rejects_bad_signature(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    token = _mint(secret="a-totally-different-secret")
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token(token)
    assert exc.value.status_code == 401


def test_verify_token_rejects_expired(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    token = _mint(exp_delta_seconds=-60)  # expired a minute ago
    with pytest.raises(AuthError):
        jwt_verify.verify_token(token)


def test_verify_token_rejects_wrong_aud(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    token = _mint(aud="some-other-service")
    with pytest.raises(AuthError):
        jwt_verify.verify_token(token)


def test_verify_token_rejects_malformed(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    with pytest.raises(AuthError):
        jwt_verify.verify_token("not-a-jwt")
    with pytest.raises(AuthError):
        jwt_verify.verify_token("")


def test_verify_token_fails_closed_without_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    # Even a "valid" token (signed with the test secret) must be rejected when
    # the server has no secret configured — fail closed, never skip.
    token = _mint()
    with pytest.raises(AuthError) as exc:
        jwt_verify.verify_token(token)
    assert exc.value.status_code == 401


def test_verify_token_rejects_alg_none(monkeypatch):
    """alg=none / unsigned tokens must never be accepted."""
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    now = _now()
    unsigned = jwt.encode(
        {
            "sub": "attacker",
            "aud": "authenticated",
            "exp": now + dt.timedelta(hours=1),
        },
        key=None,
        algorithm="none",
    )
    with pytest.raises(AuthError):
        jwt_verify.verify_token(unsigned)


def test_verify_token_requires_sub(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    now = _now()
    # Token with everything but sub.
    token = jwt.encode(
        {"aud": "authenticated", "exp": now + dt.timedelta(hours=1)},
        TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(AuthError):
        jwt_verify.verify_token(token)


# --------------------------------------------------------------------------- #
# require_user (FastAPI dependency)                                           #
# --------------------------------------------------------------------------- #


def test_require_user_accepts_bearer(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    token = _mint(sub="bob")
    claims = jwt_verify.require_user(f"Bearer {token}")
    assert claims["sub"] == "bob"


def test_require_user_bearer_case_insensitive(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    token = _mint(sub="carol")
    claims = jwt_verify.require_user(f"bEaReR {token}")
    assert claims["sub"] == "carol"


def test_require_user_missing_header_raises_401():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        jwt_verify.require_user(None)
    assert exc.value.status_code == 401


def test_require_user_garbage_raises_401(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    # Wrong scheme.
    with pytest.raises(HTTPException) as exc1:
        jwt_verify.require_user("Basic abc123")
    assert exc1.value.status_code == 401

    # Bearer scheme but garbage credential.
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

    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)

    app = FastAPI()

    @app.get("/me")
    def me(user: dict = Depends(jwt_verify.require_user)):
        return {"sub": user["sub"]}

    client = TestClient(app)

    # No header → 401.
    assert client.get("/me").status_code == 401

    # Garbage → 401.
    assert client.get("/me", headers={"Authorization": "Bearer junk"}).status_code == 401

    # Valid token → 200 and correct sub.
    token = _mint(sub="dave")
    ok = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json() == {"sub": "dave"}


# --------------------------------------------------------------------------- #
# gotrue (HTTP seam monkeypatched)                                           #
# --------------------------------------------------------------------------- #


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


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


def test_tenant_for_no_service_role(monkeypatch):
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)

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


def test_tenant_for_upsert_success(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role-key")

    captured = {}

    def fake_post(url, *, headers, json):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse(201, {})

    monkeypatch.setattr(provisioning, "_post", fake_post)

    rec = provisioning.tenant_for({"sub": "u1", "email": "u1@e.x"})
    assert rec["provisioned"] is True
    assert captured["url"] == "https://supa.example/rest/v1/user_provisioning"
    assert "merge-duplicates" in captured["headers"]["Prefer"]
    assert captured["headers"]["Authorization"] == "Bearer service-role-key"
    assert captured["json"]["sub"] == "u1"
    assert captured["json"]["tenant_id"] == "u1"


def test_tenant_for_upsert_failure_degrades(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role-key")

    def fake_post(url, *, headers, json):
        return _FakeResponse(500, {"message": "boom"})

    monkeypatch.setattr(provisioning, "_post", fake_post)

    # Must not raise; degrades to provisioned=False.
    rec = provisioning.tenant_for({"sub": "u2"})
    assert rec["provisioned"] is False
    assert rec["tenant_id"] == "u2"


def test_tenant_for_upsert_transport_error_degrades(monkeypatch):
    import httpx

    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role-key")

    def fake_post(url, *, headers, json):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(provisioning, "_post", fake_post)

    rec = provisioning.tenant_for({"sub": "u3"})
    assert rec["provisioned"] is False
