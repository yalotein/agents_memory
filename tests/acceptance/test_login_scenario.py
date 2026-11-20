"""Native sign-in errors the login scenario re-proves live (O5-F10..F12).

Offline: ``TestClient`` over the platform app and the real QA Postgres
(``AGENTS_MEMORY_TEST_QA_DSN``); mail goes to a recording backend.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent import app as app_module
from extensions.custom_services.langchain_agent.app import create_app
from extensions.memory import accounts, mail
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from scripts.acceptance.stack import free_port

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

pytestmark = pytest.mark.skipif(_APP_URL is None, reason="requires explicit loopback QA database")
PW = "pw-" + uuid.uuid4().hex[:21]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delattr(app_module._db_engine, "_engine", raising=False)
    monkeypatch.delattr(app_module._memory_repo, "_repo", raising=False)
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def emails():
    made: list[str] = []
    yield made
    eng = sa.create_engine(_APP_URL)
    with eng.begin() as c:
        c.execute(sa.text("DELETE FROM agents_memory.accounts WHERE email = ANY(:e)"), {"e": made})
        c.execute(sa.text("DELETE FROM agents_memory.auth_mail_log WHERE email_norm = ANY(:e)"), {"e": made})
    eng.dispose()


def _account(emails: list[str], *, password: str | None = PW) -> str:
    email = f"acc-{uuid.uuid4().hex[:12]}@example.invalid"
    emails.append(email)
    eng = sa.create_engine(_APP_URL)
    with eng.begin() as c:
        accounts.create_account(c, email=email, password=password)
    eng.dispose()
    return email


def _sign_in(client, email: str, password: str = "wrong-" + PW):
    return client.post("/am/v1/auth/session", json={"email": email, "password": password})


def test_wrong_password_is_fixed_text(client, emails):
    email = _account(emails)
    r = _sign_in(client, email)
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert email not in r.text and "pending" not in r.text.lower()


def test_unknown_and_pending_emails_look_identical(client, emails):
    wrong = _sign_in(client, _account(emails)).json()["error"]
    unknown = _sign_in(client, f"nobody-{uuid.uuid4().hex[:8]}@example.invalid")
    pending = _sign_in(client, _account(emails, password=None), PW)
    for r in (unknown, pending):
        err = r.json()["error"]
        assert r.status_code == 401
        assert (err["code"], err["message"]) == (wrong["code"], wrong["message"])


def test_throttle_sets_retry_after(client, emails):
    email = _account(emails)
    assert [_sign_in(client, email).status_code for _ in range(10)] == [401] * 10
    r = _sign_in(client, email, PW)  # the right password is refused too while throttled
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert r.headers["retry-after"].isdigit() and int(r.headers["retry-after"]) > 0


def test_store_down_is_503(client, monkeypatch):
    dead = sa.create_engine(sa.engine.make_url(_APP_URL).set(host="127.0.0.1", port=free_port()),
                            connect_args={"connect_timeout": 2})
    monkeypatch.setitem(vars(app_module._db_engine), "_engine", dead)
    r = _sign_in(client, "someone@example.invalid", PW)
    dead.dispose()
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert r.headers["retry-after"] == "30"


def test_magic_link_unknown_email_is_202_and_creates_nothing(client, emails, monkeypatch):
    sent: list = []
    monkeypatch.setitem(mail.BACKENDS, "record", sent.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no-reply@example.com>")
    email = f"acc-{uuid.uuid4().hex[:12]}-x@example.invalid"
    emails.append(email)
    r = client.post("/am/v1/auth/magic-link", json={"email": email})
    assert (r.status_code, r.json()) == (202, {}) and sent == []
    eng = sa.create_engine(_APP_URL)
    with eng.connect() as c:
        assert accounts.find_by_email(c, email) is None
    eng.dispose()
