"""Native ``/login`` and ``/auth/password`` (P3-10): real QA Postgres."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from agents_memory.memory import accounts
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.platform.app import create_app

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")
PW = "pw-0123456789"


@pytest.fixture
def engine():
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    created: list[str] = []
    eng.created = created  # type: ignore[attr-defined]
    yield eng
    with eng.begin() as c:
        c.execute(
            sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"), {"u": created}
        )
    eng.dispose()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delattr("agents_memory.platform.app._db_engine._engine", raising=False)
    return TestClient(create_app())


@pytest.fixture
def account(engine):
    email = f"login-{uuid.uuid4().hex[:10]}@example.com"
    with engine.begin() as c:
        user = accounts.create_account(c, email=email, password=PW)
    engine.created.append(user["user_id"])
    return SimpleNamespace(email=email, password=PW, user_id=user["user_id"])


@pytest.fixture
def pending_account_with_invite(engine):
    with engine.begin() as c:
        user = accounts.create_account(c, email=f"inv-{uuid.uuid4().hex[:10]}@example.com")
        token = accounts.issue_token(c, user["user_id"], "invite")
    engine.created.append(user["user_id"])
    return SimpleNamespace(token=token, email=user["email"], user_id=user["user_id"])


@requires_db
def test_login_returns_session_shape_and_bearer_works(client, account):
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email.upper(), "password": account.password}
    )
    body = r.json()
    assert (
        r.status_code == 200
        and "refresh_token" not in body
        and body["access_token"].startswith("ams_")
    )
    assert body["token_type"] == "bearer" and body["expires_at"]
    assert (body["user_id"], body["email"]) == (account.user_id, account.email)
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    me = client.get("/am/v1/me", headers=headers)
    assert me.status_code == 200 and me.json()["user_id"] == account.user_id
    assert me.json()["email"] == account.email
    assert (
        client.get("/am/v1/me", headers={"Authorization": "Bearer ams_not-a-session"}).status_code
        == 401
    )


@requires_db
def test_wrong_password_401_without_detail_leak(client, account, pending_account_with_invite):
    for email in (account.email, pending_account_with_invite.email, "nobody-x@example.com"):
        r = client.post(
            "/am/v1/auth/session", json={"email": email, "password": "wrong-password-1"}
        )
        assert r.status_code == 401
        assert email not in r.text and "pending" not in r.text
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"


@requires_db
def test_eleventh_failure_is_429_with_retry_after(client, account):
    for _ in range(10):
        assert (
            client.post(
                "/am/v1/auth/session", json={"email": account.email, "password": "wrong-password-1"}
            ).status_code
            == 401
        )
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    )
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


@requires_db
def test_failures_count_per_address_with_a_higher_cap_per_email(account, monkeypatch):  # MSEC-10
    from agents_memory.platform import app_routes_auth

    monkeypatch.setattr(app_routes_auth, "LOGIN_EMAIL_LIMIT", 12)
    monkeypatch.delattr("agents_memory.platform.app._db_engine._engine", raising=False)
    app = create_app()
    there, here = (TestClient(app, client=(ip, 5000)) for ip in ("203.0.113.7", "198.51.100.9"))
    wrong = {"email": account.email, "password": "wrong-password-1"}
    for _ in range(10):
        assert there.post("/am/v1/auth/session", json=wrong).status_code == 401
    assert there.post("/am/v1/auth/session", json=wrong).status_code == 429
    good = {"email": account.email, "password": account.password}
    assert (
        here.post("/am/v1/auth/session", json=good).status_code == 200
    )  # a stranger cannot lock the owner out
    for _ in range(2):
        assert here.post("/am/v1/auth/session", json=wrong).status_code == 401
    assert (
        here.post("/am/v1/auth/session", json=good).status_code == 429
    )  # the per-email cap still holds


@requires_db
def test_disabled_account_is_403_and_its_session_401(client, account, engine):
    token = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    ).json()["access_token"]
    with engine.begin() as c:
        accounts.disable(c, account.user_id)
    assert client.get("/am/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCOUNT_DISABLED"


@requires_db
def test_set_password_route(client, pending_account_with_invite):
    body = {"token": pending_account_with_invite.token, "password": "short"}
    assert (
        client.post("/am/v1/auth/password", json=body).status_code == 400
    )  # weak: the link survives
    body["password"] = PW
    assert client.post("/am/v1/auth/password", json=body).status_code == 204
    reuse = client.post("/am/v1/auth/password", json=body)
    assert reuse.status_code == 400 and reuse.json()["error"]["code"] == "TOKEN_INVALID"
    login = client.post(
        "/am/v1/auth/session", json={"email": pending_account_with_invite.email, "password": PW}
    )
    assert login.status_code == 200


@requires_db
def test_me_saves_and_returns_the_account_language(client, account):  # NEW-059, ruling F6
    token = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    )
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    assert client.get("/am/v1/me", headers=headers).json()["language"] is None  # never chose
    r = client.patch("/am/v1/me", json={"language": "zh"}, headers=headers)
    assert r.status_code == 200 and r.json() == {"user_id": account.user_id, "language": "zh"}
    assert client.get("/am/v1/me", headers=headers).json()["language"] == "zh"
    bad = client.patch("/am/v1/me", json={"language": "fr"}, headers=headers)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.patch("/am/v1/me", json={"language": "en"}).status_code == 401
