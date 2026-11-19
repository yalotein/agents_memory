"""Shared helpers and fixtures for the split ``test_orchestrator_slice_e2e.py`` suites (pure move)."""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason=(
        "requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN); set it to run the "
        "orchestrator slice e2e against a real Postgres"
    ),
)

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
jwt_verify = importlib.import_module("extensions.custom_services.langchain_agent.auth.jwt_verify")

SUB = "sub-m6-orchestrator-e2e"
ACCESS_TOKEN = "m6-e2e-valid-token"


def _claims(token: str) -> dict[str, Any]:
    if token != ACCESS_TOKEN:
        raise AuthError("invalid token")
    return {"sub": SUB, "email": "m6@example.com", "aud": "authenticated", "role": "authenticated"}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Real app; GoTrue verify stubbed; the memory repo is the REAL store."""
    monkeypatch.setattr(jwt_verify, "verify_token", lambda token: _claims(token))
    # Drop any cached repo so this client binds to the current DSN.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._memory_repo._repo",
        raising=False,
    )
    return TestClient(app_module.create_app())

