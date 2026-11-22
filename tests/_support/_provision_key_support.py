"""Shared helpers and fixtures for the split ``test_provision_key.py`` suites (pure move)."""

from __future__ import annotations

import os
import re
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from agents_memory.auth.principal import principal_from_account
from agents_memory.memory import accounts, keymint
from agents_memory.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from agents_memory.platform.app import create_app
from agents_memory.platform.auth import live_principal

SUB = "sub-provision-test"
ACCESS_TOKEN = "ams_valid-test-token"  # a native session token for SUB
TEAM_KEY = "team_" + "d" * 32  # well-formed team id, never seeded → unknown team
PASSWORD = "pw-provision-test"  # the password the patched check accepts (minting asks for it)


def _check_password(conn, user_id: str, password: str) -> None:
    if password != PASSWORD:
        raise accounts.InvalidCredentials()


def trust_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixed session users have no stored password: accept :data:`PASSWORD` for them."""
    monkeypatch.setattr(accounts, "check_password", _check_password)


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App with the session lookup and keymint patched so these tests never reach Postgres."""
    monkeypatch.setattr(live_principal, "_resolve_session", _session)
    trust_password(monkeypatch)
    mint_mock = Mock(
        return_value=("sk_am_test_plaintext_key", "key-id-1"),
    )
    monkeypatch.setattr(keymint, "mint_key", mint_mock)

    revoke_mock = Mock(side_effect=lambda conn, key_id, sub: key_id == "key-id-1")
    monkeypatch.setattr(keymint, "revoke_key", revoke_mock)

    list_keys_mock = Mock(
        return_value=[
            {
                "key_id": "key-id-1",
                "label": "test",
                "host": None,
                "status": "active",
                "created_at": "2026-06-23T00:00:00+00:00",
                "revoked_at": None,
                "revoked_reason": None,
                "pinned_workspace_id": None,
            }
        ],
    )
    monkeypatch.setattr(keymint, "list_keys", list_keys_mock)

    # Reset the lazy engine cache so the DSN-unset tests can exercise the
    # misconfig path, and so test order doesn't matter.
    monkeypatch.delattr(
        "agents_memory.platform.app._db_engine._engine",
        raising=False,
    )

    # Stash the mocks on the fixture object for ergonomic assertions in tests.
    app_obj = create_app()
    app_obj.state.mint_mock = mint_mock
    app_obj.state.revoke_mock = revoke_mock
    app_obj.state.list_keys_mock = list_keys_mock
    return app_obj


@pytest.fixture
def client(app):
    return TestClient(app)


def _session(token: str) -> tuple:
    """``live_principal._resolve_session`` for the one known token."""
    if token != ACCESS_TOKEN:
        raise live_principal._unauthorized("session")
    return principal_from_account(SUB), {
        "sub": SUB,
        "email": "provision-test@example.com",
        "am_session": True,
    }


# --------------------------------------------------------------------------- #
# /provision-key
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# Full DB integration: ensure /provision-key actually writes to api_keys.
# This is separate from the auth-layer mocks above and needs a real DSN.
# --------------------------------------------------------------------------- #

_TEST_QA_DSN = os.environ.get("AGENTS_MEMORY_TEST_QA_DSN", "").strip()
if _TEST_QA_DSN:
    try:
        _test_qa_url = make_url(_TEST_QA_DSN)
    except Exception as exc:
        raise RuntimeError("AGENTS_MEMORY_TEST_QA_DSN is not a valid SQLAlchemy URL") from exc
    if _test_qa_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("key endpoint DB tests require a loopback QA database")
    if not re.search(
        r"(?:^|[_-])(qa|test)(?:$|[_-])",
        _test_qa_url.database or "",
        re.IGNORECASE,
    ):
        raise RuntimeError("key endpoint DB tests require a database named with qa/test")
    _APP_URL = to_sqlalchemy_url(_TEST_QA_DSN)
else:
    # Never inherit a writable target from AGENTS_MEMORY_DSN or secrets.env.
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason="requires explicit loopback AGENTS_MEMORY_TEST_QA_DSN (database name contains qa/test)",
)


@pytest.fixture(autouse=True)
def use_explicit_qa_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep route-created engines on the explicitly opted-in QA database."""
    if _TEST_QA_DSN:
        monkeypatch.setenv(APP_DSN_ENV, _TEST_QA_DSN)


@pytest.fixture(scope="module")
def engine() -> Any:
    """The owner DSN: these tests seed, inspect and clean up committed rows past row-level
    security; the routes under test connect as am_app through ``use_explicit_qa_dsn``."""
    from _repo_test_support import _OWNER_URL

    assert _APP_URL is not None and _OWNER_URL is not None
    import sqlalchemy as sa

    eng = sa.create_engine(
        _OWNER_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def db_conn(engine: Any):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()
