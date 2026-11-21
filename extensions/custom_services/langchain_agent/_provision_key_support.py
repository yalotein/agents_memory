"""Shared helpers and fixtures for the split ``test_provision_key.py`` suites (pure move)."""

from __future__ import annotations

import os
import re
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth import jwt_verify
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory import keymint
from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url

SUB = "sub-provision-test"
ACCESS_TOKEN = "valid-test-token"
TEAM_KEY = "team_" + "d" * 32  # well-formed team id, never seeded → unknown team


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    """App with auth and keymint patched so tests never call Supabase or Postgres."""
    monkeypatch.setattr(
        jwt_verify,
        "verify_token",
        lambda token: _claims(token),
    )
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
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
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


def _claims(token: str) -> dict[str, Any]:
    if token != ACCESS_TOKEN:
        raise AuthError("invalid token")
    return {
        "sub": SUB,
        "email": "provision-test@example.com",
        "aud": "authenticated",
        "role": "authenticated",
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
    assert _APP_URL is not None
    import sqlalchemy as sa

    eng = sa.create_engine(
        _APP_URL,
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


