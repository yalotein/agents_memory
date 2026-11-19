"""Tests for the orchestrator's provisioned-key auth seam (Phase 4)."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import extensions.custom_services.langchain_agent.app as app_module
from extensions.auth.apikey import Identity
from extensions.auth.principal import principal_from_identity
from extensions.custom_services.langchain_agent import _provision_key_support
from extensions.custom_services.langchain_agent._provision_key_support import (
    ACCESS_TOKEN,
    SUB,
    TEAM_KEY,
)
from extensions.custom_services.langchain_agent.auth import live_principal
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory import keymint

# Shared fixtures, re-bound so pytest collects them in this module.
app = _provision_key_support.app
client = _provision_key_support.client
use_explicit_qa_dsn = _provision_key_support.use_explicit_qa_dsn
engine = _provision_key_support.engine
db_conn = _provision_key_support.db_conn



def test_provision_key_returns_plaintext_once(client: TestClient) -> None:
    resp = client.post(
        "/provision-key",
        json={"label": "claude-code", "host": "host-a"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["api_key"] == "sk_am_test_plaintext_key"
    assert body["key_id"] == "key-id-1"
    assert body["tenant_id"] == SUB
    assert body["user_id"] == SUB

    # Mint was called with the right identity and metadata.
    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    assert mint_mock.call_count == 1
    _args, kwargs = mint_mock.call_args
    # mint_key(conn, sub=..., tenant=..., user=..., label=..., host=...) — sub/tenant/user are kwargs.
    assert kwargs["sub"] == SUB
    assert kwargs["tenant"] == SUB
    assert kwargs["user"] == SUB
    assert kwargs["label"] == "claude-code"
    assert kwargs["host"] == "host-a"
    # Personal mints keep the keymint default origin ('provisioned').
    assert "tenant_origin" not in kwargs


def test_provision_key_requires_auth(client: TestClient) -> None:
    resp = client.post("/provision-key", json={})
    assert resp.status_code == 401


def test_provision_key_rejects_invalid_token(client: TestClient) -> None:
    resp = client.post(
        "/provision-key",
        json={},
        headers={"Authorization": "Bearer bad-token"},
    )
    assert resp.status_code == 401


def test_provision_key_returns_409_when_per_user_cap_hit(
    client: TestClient,
) -> None:
    """A user who has already minted MAX_ACTIVE_KEYS_PER_SUB keys gets a 409."""
    mint_mock: Mock = client.app.state.mint_mock  # type: ignore[attr-defined]
    mint_mock.side_effect = keymint.KeyLimitExceeded(
        f"user {SUB} already has 10 active keys (cap 10); revoke one before provisioning another"
    )
    try:
        resp = client.post(
            "/provision-key",
            json={},
            headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "KEY_LIMIT_REACHED"
    finally:
        mint_mock.side_effect = None
        mint_mock.return_value = ("sk_am_test_plaintext_key", "key-id-1")


# --------------------------------------------------------------------------- #
# Front door: shared-scope (team) identities — the M3 two-dependency split     #
# require_personal_identity rejects team keys with 403 at /tenant, /keys and #
# /provision-key; /agent binds require_live_principal and admits them (a     #
# shared-scope step over the team namespace).                                 #
# --------------------------------------------------------------------------- #


class _FakeAgentRepo:
    """Minimal in-memory stand-in for the MemoryRepo seam behind /agent."""

    def __init__(self) -> None:
        self.memories: list[dict] = []

    def recall_memories(self, scope, *, query=None, kind=None, limit=10):
        return [
            {"memory_id": m["memory_id"], "kind": m["kind"], "content": m["content"]}
            for m in self.memories
        ][:limit]

    def record_memory(self, scope, content, *, kind="note", tags=None, **kw):
        memory = {
            "memory_id": f"mem-{len(self.memories) + 1}",
            "kind": kind,
            "content": content,
        }
        self.memories.append(memory)
        return memory


@pytest.fixture
def team_key_client(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    """Client whose sk_am_ verification resolves ANY key to a shared-scope
    (team) identity — simulates a member presenting a real team key. The
    /agent memory seam is faked so the admitted step never touches a store."""
    app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        principal_from_identity(Identity(tenant=TEAM_KEY, user=SUB)),
        {"sub": SUB, "am_api_key": True},
    )
    monkeypatch.setattr(app_module, "_memory_repo", lambda: _FakeAgentRepo())
    return TestClient(app)


def test_team_key_rejected_with_403_at_provision_key(
    team_key_client: TestClient,
) -> None:
    resp = team_key_client.post(
        "/provision-key",
        json={},
        headers={"Authorization": "Bearer sk_am_team_key"},
    )
    assert resp.status_code == 403


def test_team_key_admitted_at_agent_with_team_principal(
    team_key_client: TestClient,
) -> None:
    """M3: /agent binds require_live_principal — a team
    key is admitted and runs a shared-scope step; the response echoes the
    diverging dimensions: tenant_id is the team, sub/principal_id the member."""
    resp = team_key_client.post(
        "/agent",
        json={"message": "hi", "session_id": str(uuid.uuid4())},
        headers={"Authorization": "Bearer sk_am_team_key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == TEAM_KEY
    assert body["sub"] == SUB
    assert body["principal_id"] == SUB
    assert body["recorded_memory_id"]


def test_team_key_rejected_with_403_at_keys_and_tenant(
    team_key_client: TestClient,
) -> None:
    headers = {"Authorization": "Bearer sk_am_team_key"}
    assert team_key_client.get("/keys", headers=headers).status_code == 403
    assert team_key_client.get("/tenant", headers=headers).status_code == 403


def test_personal_key_still_authenticates_at_provision_key(
    client: TestClient,
) -> None:
    """The 403 gate is scoped to shared identities: personal keys mint as before."""
    resp = client.post(
        "/provision-key",
        json={"label": "personal"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )
    assert resp.status_code == 200


# --------------------------------------------------------------------------- #
# /keys
# --------------------------------------------------------------------------- #


def test_list_keys_returns_callers_keys(client: TestClient) -> None:
    resp = client.get("/keys", headers={"Authorization": f"Bearer {ACCESS_TOKEN}"})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["keys"]) == 1
    assert body["keys"][0]["key_id"] == "key-id-1"

    list_keys_mock: Mock = client.app.state.list_keys_mock  # type: ignore[attr-defined]
    assert list_keys_mock.call_count == 1
    # list_keys(conn, sub, *, include_revoked=...) — sub is positional, include_revoked is kw.
    args, kwargs = list_keys_mock.call_args
    assert args[1] == SUB
    assert kwargs["include_revoked"] is False


def test_list_keys_can_include_revoked(client: TestClient) -> None:
    resp = client.get(
        "/keys?include_revoked=true",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    list_keys_mock: Mock = client.app.state.list_keys_mock  # type: ignore[attr-defined]
    _args, kwargs = list_keys_mock.call_args
    assert kwargs["include_revoked"] is True


def test_list_keys_requires_auth(client: TestClient) -> None:
    resp = client.get("/keys")
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# DELETE /keys/{key_id}
# --------------------------------------------------------------------------- #


def test_revoke_key_returns_success_when_revoked(client: TestClient) -> None:
    resp = client.delete(
        "/keys/key-id-1",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"revoked": True}

    revoke_mock: Mock = client.app.state.revoke_mock  # type: ignore[attr-defined]
    assert revoke_mock.call_count == 1
    args, _kwargs = revoke_mock.call_args
    # revoke_key(conn, key_id, sub) — all positional.
    assert args[1] == "key-id-1"
    assert args[2] == SUB


def test_revoke_key_returns_404_when_not_owned_or_missing(client: TestClient) -> None:
    resp = client.delete(
        "/keys/key-id-other",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 404


def test_revoke_key_requires_auth(client: TestClient) -> None:
    resp = client.delete("/keys/key-id-1")
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /magic-link
# --------------------------------------------------------------------------- #


def test_magic_link_returns_sent_ack(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from extensions.custom_services.langchain_agent.auth import gotrue

    calls: list[str] = []

    def _fake_magic_link(email: str) -> dict:
        calls.append(email)
        return {"message": "ok"}

    monkeypatch.setattr(gotrue, "magic_link", _fake_magic_link)

    resp = client.post("/magic-link", json={"email": "user@example.com"})

    assert resp.status_code == 200
    assert resp.json() == {"sent": True}
    assert calls == ["user@example.com"]


def test_magic_link_returns_error_on_auth_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from extensions.custom_services.langchain_agent.auth import gotrue

    def _fake_magic_link(email: str) -> dict:
        raise AuthError("invalid email", status_code=400)

    monkeypatch.setattr(gotrue, "magic_link", _fake_magic_link)

    resp = client.post("/magic-link", json={"email": "bad"})

    # Every GoTrue AuthError renders as UNAUTHORIZED whatever its status (until P5-2).
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"


# --------------------------------------------------------------------------- #
# DSN misconfiguration
# --------------------------------------------------------------------------- #


def test_provision_key_returns_500_when_dsn_is_unset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Clear the cached engine and force resolve_dsn to raise so the DB path
    # raises a clean 500 envelope.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    monkeypatch.setattr(
        "extensions.custom_services.langchain_agent.app.resolve_dsn",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("DSN unset")),
    )

    resp = client.post(
        "/provision-key",
        json={},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "STORE_UNAVAILABLE"


def test_list_keys_returns_500_when_dsn_is_unset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._db_engine._engine",
        raising=False,
    )
    monkeypatch.setattr(
        "extensions.custom_services.langchain_agent.app.resolve_dsn",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("DSN unset")),
    )

    resp = client.get("/keys", headers={"Authorization": f"Bearer {ACCESS_TOKEN}"})

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "STORE_UNAVAILABLE"


