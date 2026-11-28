"""``am admin users`` (P3-10): operator account admin over the local DSN.

The CLI commits, so every test uses unique emails and deletes its accounts.
"""

from __future__ import annotations

import io
import json
import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import _APP_URL, requires_db

from agents_memory.memory import accounts
from agents_memory.memory.cli import main

PW = "pw-0123456789"


@pytest.fixture
def qa_env():
    """Yield an email factory; delete every account it handed out afterwards."""
    emails: list[str] = []

    def make(prefix: str = "op") -> str:
        emails.append(f"{prefix}-{uuid.uuid4().hex[:10]}@example.com")
        return emails[-1]

    yield make
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    try:
        with eng.begin() as c:
            c.execute(
                sa.text("DELETE FROM agents_memory.accounts WHERE email = ANY(:e)"), {"e": emails}
            )
    finally:
        eng.dispose()


def _account(email: str) -> dict | None:
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    try:
        with eng.connect() as c:
            return accounts.find_by_email(c, email)
    finally:
        eng.dispose()


@requires_db
def test_create_prints_link_once_and_no_password(capsys, qa_env):
    email = qa_env()
    assert main(["admin", "users", "create", "--email", email]) == 0
    out = capsys.readouterr().out
    assert out.count("#/password?token=amt_") == 1 and "Created account" in out
    assert _account(email)["status"] == "pending"


@requires_db
def test_create_with_password_stdin_is_active(capsys, qa_env, monkeypatch):
    email = qa_env()
    monkeypatch.setattr("sys.stdin", io.StringIO(PW + "\n"))
    assert main(["admin", "users", "create", "--email", email, "--password-stdin", "--json"]) == 0
    captured = capsys.readouterr()
    body = json.loads(captured.out)
    assert body["status"] == "active" and body["email"] == email and "link" not in body
    assert PW not in captured.out and PW not in captured.err
    assert _account(email)["status"] == "active"


@requires_db
def test_create_claims_a_pending_user_id(capsys, qa_env):
    email, legacy = qa_env(), f"sub-legacy-{uuid.uuid4().hex[:10]}"
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    try:
        with eng.begin() as c:
            accounts.ensure_pending(c, legacy)
        assert (
            main(["admin", "users", "create", "--email", email, "--user-id", legacy, "--json"]) == 0
        )
        body = json.loads(capsys.readouterr().out)
        assert body["user_id"] == legacy and body["link"].count("token=amt_") == 1
    finally:
        with eng.begin() as c:
            c.execute(
                sa.text("DELETE FROM agents_memory.accounts WHERE user_id = :u"), {"u": legacy}
            )
        eng.dispose()


@requires_db
def test_create_duplicate_email_exits_1(capsys, qa_env):
    email = qa_env()
    assert main(["admin", "users", "create", "--email", email]) == 0
    capsys.readouterr()
    assert main(["admin", "users", "create", "--email", email.upper()]) == 1
    assert "error: email already has an account" in capsys.readouterr().err


@requires_db
def test_disable_needs_yes(capsys, qa_env):
    email = qa_env()
    assert main(["admin", "users", "create", "--email", email]) == 0
    assert main(["admin", "users", "disable", "--email", email]) == 3
    assert _account(email)["status"] == "pending"
    assert main(["admin", "users", "disable", "--email", email, "--yes", "--json"]) == 0
    body = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert body["sessions_revoked"] == 0 and body["keys_revoked"] == 0
    assert _account(email)["status"] == "disabled"


@requires_db
def test_reset_password_link_and_stdin(capsys, qa_env, monkeypatch):
    email = qa_env()
    assert main(["admin", "users", "create", "--email", email]) == 0
    capsys.readouterr()
    assert main(["admin", "users", "reset-password", "--email", email]) == 0
    assert capsys.readouterr().out.count("#/password?token=amt_") == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(PW + "\n"))
    assert main(["admin", "users", "reset-password", "--email", email, "--password-stdin"]) == 0
    assert _account(email)["status"] == "active"


@requires_db
def test_unknown_account_exits_1(capsys, qa_env):
    assert main(["admin", "users", "reset-password", "--email", "x-unknown@example.com"]) == 1
    assert "error: account not found" in capsys.readouterr().err
    assert main(["admin", "users", "disable", "--user-id", "no-such-user", "--yes"]) == 1
