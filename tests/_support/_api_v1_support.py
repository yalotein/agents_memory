"""Fixtures for the HTTP ``/am/v1`` tests: the app, an owner engine that cleans up, accounts,
keys, a session client and a recording mail backend."""

from __future__ import annotations

import re
import uuid
from types import SimpleNamespace

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from agents_memory.memory import accounts, keymint, mail, teams
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.platform import app as app_module
from agents_memory.platform.app import create_app

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")
PW = "pw-0123456789"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delattr(app_module._db_engine, "_engine", raising=False)
    monkeypatch.delattr(app_module._memory_repo, "_repo", raising=False)
    application = create_app()
    with TestClient(application):  # runs the lifespan, which disposes the engine at exit
        yield application


@pytest.fixture
def client(app):
    return TestClient(app)


def _as(app, credential: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {credential}"})


@pytest.fixture
def engine():
    """Seeds and cleanup run as the owner (row-level security); the app under test uses am_app."""
    eng = sa.create_engine(_support._OWNER_URL, connect_args={"connect_timeout": 5})
    made = SimpleNamespace(users=[], teams=[], emails=[])
    eng.made = made  # type: ignore[attr-defined]
    yield eng
    with eng.begin() as c:
        for table in (
            "investigation_events",
            "team_policies",
            "api_keys",
            "memberships",
            "membership_events",
        ):
            c.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = ANY(:t)"),
                {"t": made.teams},
            )
        c.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = ANY(:t)"), {"t": made.teams}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"), {"u": made.users}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"), {"u": made.users}
        )
        c.execute(
            sa.text("DELETE FROM agents_memory.auth_mail_log WHERE email_norm = ANY(:e)"),
            {"e": made.emails},
        )
    eng.dispose()


@pytest.fixture
def account(engine):
    email = f"v1-{uuid.uuid4().hex[:10]}@example.com"
    with engine.begin() as c:
        user = accounts.create_account(c, email=email, password=PW)
    engine.made.users.append(user["user_id"])
    engine.made.emails += [email, "nobody@example.com"]
    return SimpleNamespace(email=email, password=PW, user_id=user["user_id"])


def _mint(engine, user_id: str, team: str | None = None) -> tuple[str, str]:
    with engine.begin() as c:
        if team:
            return keymint.mint_key(c, sub=user_id, tenant=team, user=user_id, tenant_origin="team")
        return keymint.mint_key(c, sub=user_id, tenant=user_id, user=user_id)


@pytest.fixture
def personal(app, engine, account):
    return _as(app, _mint(engine, account.user_id)[0])


@pytest.fixture
def key_id(engine, account):
    return _mint(engine, account.user_id)[1]


@pytest.fixture
def team_id(engine, account):
    with engine.begin() as c:
        team = teams.create_team(c, display_name="v1-team", created_by=account.user_id)["tenant"]
    engine.made.teams.append(team)
    return team


@pytest.fixture
def pinned(app, engine, account, team_id):
    return _as(app, _mint(engine, account.user_id, team=team_id)[0])


@pytest.fixture
def session_client(app, client, account):
    r = client.post(
        "/am/v1/auth/session", json={"email": account.email, "password": account.password}
    )
    assert r.status_code == 200 and r.json()["access_token"].startswith("ams_")
    return _as(app, r.json()["access_token"])


@pytest.fixture
def personal_with_three_keys(personal, engine, account):
    _mint(engine, account.user_id)
    _mint(engine, account.user_id)
    return personal


@pytest.fixture
def broken_engine(app, monkeypatch):
    dead = sa.create_engine(
        sa.engine.make_url(_APP_URL).set(port=1), connect_args={"connect_timeout": 2}
    )
    monkeypatch.setitem(vars(app_module._db_engine), "_engine", dead)
    yield dead
    dead.dispose()


@pytest.fixture
def mail_recorder(monkeypatch):
    sent: list = []
    monkeypatch.setitem(mail.BACKENDS, "record", sent.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no-reply@example.com>")

    return _Recorder(sent)


class _Recorder:
    """The recording mail backend's messages; ``token`` reads the newest link of a purpose."""

    def __init__(self, raw: list):
        self.raw = raw

    @property
    def sent(self) -> list:
        return [SimpleNamespace(to=m["To"]) for m in self.raw]

    def token(self, purpose: str) -> str:
        bodies = "\n".join(m.get_content() for m in self.raw)
        return re.findall(rf"#/auth/{purpose}\?token=(\S+)", bodies)[-1]
