"""M6 e2e: ``POST /agent`` persists and recalls memory through the orchestrator path.

End-to-end proof that the orchestrator owns memory: an authenticated chat
request persists an interaction, and a second request on the same thread
recalls it — through the real app (``create_app()`` + ``TestClient``), the M4
principal seam, and the real :class:`~extensions.memory.repo.MemoryRepo` /
Postgres store. No mocks on the memory path; auth is the real app seam with
the remote GoTrue verify monkeypatched (same technique as
``extensions/custom_services/langchain_agent/test_provision_key.py``).

Runs FOR REAL when ``AGENTS_MEMORY_DSN`` is set (the CI ``memory-gates`` job's
provisioned Postgres; locally, point it at a throwaway database — never the
live store). Without a DSN it self-skips with a clear reason.
"""

from __future__ import annotations

import importlib
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

pytestmark = pytest.mark.e2e

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason=(
        f"{APP_DSN_ENV} not configured (env or secrets.env); set it to run the "
        "orchestrator slice e2e against a real Postgres"
    ),
)

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
jwt_verify = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.jwt_verify"
)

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


@requires_db
def test_agent_persists_then_recalls_memory(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    thread_id = str(uuid.uuid4())
    marker = f"editor-preference-Vim-{uuid.uuid4().hex[:8]}"

    # 1. Persist: this interaction must land in the memory store.
    first = client.post(
        "/agent",
        headers=headers,
        json={"message": f"My favorite editor is {marker}", "session_id": thread_id},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["principal_id"] == SUB
    assert first_body["thread_id"] == thread_id
    assert first_body["recorded_memory_id"]
    assert first_body["recalled"] == []

    # 2. Recall: the second request on the SAME thread must surface the marker.
    second = client.post(
        "/agent",
        headers=headers,
        json={"message": "What editor do I prefer?", "session_id": thread_id},
    )
    assert second.status_code == 200
    second_body = second.json()
    assert marker in second_body["response"]
    assert any(marker in m["content"] for m in second_body["recalled"])


@requires_db
def test_agent_recall_is_scoped_to_thread(client: TestClient) -> None:
    """A different thread must NOT see this thread's memory (scope isolation)."""
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    marker = f"thread-secret-{uuid.uuid4().hex[:8]}"

    first = client.post(
        "/agent",
        headers=headers,
        json={"message": f"remember {marker}", "session_id": str(uuid.uuid4())},
    )
    assert first.status_code == 200

    other = client.post(
        "/agent",
        headers=headers,
        json={"message": "what do you remember?", "session_id": str(uuid.uuid4())},
    )
    assert other.status_code == 200
    assert marker not in other.json()["response"]


@requires_db
def test_agent_requires_auth_even_with_dsn(client: TestClient) -> None:
    resp = client.post("/agent", json={"message": "hi", "session_id": str(uuid.uuid4())})
    assert resp.status_code == 401


@requires_db
def test_agent_missing_scope_is_fail_closed(client: TestClient) -> None:
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        json={"message": "no scope"},
    )
    assert resp.status_code == 400
