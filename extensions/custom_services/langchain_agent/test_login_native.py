"""Native ``/login`` and ``/auth/password`` (P3-10): real QA Postgres, no GoTrue."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.app import create_app
from extensions.memory import accounts
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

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
        c.execute(sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"), {"u": created})
    eng.dispose()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delattr("extensions.custom_services.langchain_agent.app._db_engine._engine", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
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
    r = client.post("/login", json={"email": account.email.upper(), "password": account.password})
    body = r.json()
    assert r.status_code == 200 and body["refresh_token"] is None and body["access_token"].startswith("ams_")
    assert body["token_type"] == "bearer" and body["expires_in"] == 8 * 3600
    assert body["user"] == {"id": account.user_id, "email": account.email}
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    tenant = client.get("/tenant", headers=headers)
    assert tenant.status_code == 200 and tenant.json()["tenant_id"] == account.user_id
    assert tenant.json()["email"] == account.email
    assert client.get("/tenant", headers={"Authorization": "Bearer ams_not-a-session"}).status_code == 401


@requires_db
def test_wrong_password_401_without_detail_leak(client, account, pending_account_with_invite):
    for email in (account.email, pending_account_with_invite.email, "nobody-x@example.com"):
        r = client.post("/login", json={"email": email, "password": "wrong-password-1"})
        assert r.status_code == 401
        assert email not in r.text and "pending" not in r.text
        assert r.json()["error"]["message"] == "invalid email or password"


@requires_db
def test_eleventh_failure_is_429_with_retry_after(client, account):
    for _ in range(10):
        assert client.post("/login", json={"email": account.email, "password": "wrong-password-1"}).status_code == 401
    r = client.post("/login", json={"email": account.email, "password": account.password})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


@requires_db
def test_disabled_account_is_403_and_its_session_401(client, account, engine):
    token = client.post("/login", json={"email": account.email, "password": account.password}).json()["access_token"]
    with engine.begin() as c:
        accounts.disable(c, account.user_id)
    assert client.get("/tenant", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    r = client.post("/login", json={"email": account.email, "password": account.password})
    assert r.status_code == 403 and r.json()["error"]["message"] == "account disabled"


@requires_db
def test_set_password_route(client, pending_account_with_invite):
    body = {"token": pending_account_with_invite.token, "password": "short"}
    assert client.post("/auth/password", json=body).status_code == 400  # weak: the link survives
    body["password"] = PW
    assert client.post("/auth/password", json=body).status_code == 204
    reuse = client.post("/auth/password", json=body)
    assert reuse.status_code == 400 and reuse.json()["error"]["message"] == "invalid or expired link"
    login = client.post("/login", json={"email": pending_account_with_invite.email, "password": PW})
    assert login.status_code == 200
