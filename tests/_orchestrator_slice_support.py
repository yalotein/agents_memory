"""Shared helpers and fixtures for the split ``test_orchestrator_slice_e2e.py`` suites (pure move)."""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.auth.principal import principal_from_account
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
live_principal = importlib.import_module("extensions.custom_services.langchain_agent.auth.live_principal")

SUB = "sub-m6-orchestrator-e2e"
ACCESS_TOKEN = "ams_m6-e2e-valid-token"  # a native session token for SUB


def _session(token: str) -> tuple[Any, dict[str, Any]]:
    """``live_principal._resolve_session`` for the one known token."""
    if token != ACCESS_TOKEN:
        raise live_principal._unauthorized("session")
    return principal_from_account(SUB), {"sub": SUB, "email": "m6@example.com", "am_session": True}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Real app; the session lookup stubbed; the memory repo is the REAL store."""
    monkeypatch.setattr(live_principal, "_resolve_session", _session)
    # Drop any cached repo so this client binds to the current DSN.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._memory_repo._repo",
        raising=False,
    )
    return TestClient(app_module.create_app())

