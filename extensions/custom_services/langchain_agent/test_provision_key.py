"""Tests for the orchestrator's provisioned-key auth seam (Phase 4)."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth import jwt_verify
from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory import keymint
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import KeyResolver

SUB = "sub-provision-test"
ACCESS_TOKEN = "valid-test-token"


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
                "tenant": SUB,
                "user_id": SUB,
                "label": "test",
                "host": None,
                "status": "active",
                "created_at": "2026-06-23T00:00:00+00:00",
                "revoked_at": None,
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
    args, kwargs = mint_mock.call_args
    # mint_key(conn, sub=..., tenant=..., user=..., label=..., host=...) — sub/tenant/user are kwargs.
    assert kwargs["sub"] == SUB
    assert kwargs["tenant"] == SUB
    assert kwargs["user"] == SUB
    assert kwargs["label"] == "claude-code"
    assert kwargs["host"] == "host-a"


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
        assert "cap" in resp.json()["detail"].lower()
    finally:
        mint_mock.side_effect = None
        mint_mock.return_value = ("sk_am_test_plaintext_key", "key-id-1")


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
    args, kwargs = list_keys_mock.call_args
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
    args, kwargs = revoke_mock.call_args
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

    assert resp.status_code == 400
    assert "error" in resp.json()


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

    assert resp.status_code == 500
    assert "memory store not configured" in resp.json()["detail"]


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

    assert resp.status_code == 500
    assert "memory store not configured" in resp.json()["detail"]


# --------------------------------------------------------------------------- #
# Full DB integration: ensure /provision-key actually writes to api_keys.
# This is separate from the auth-layer mocks above and needs a real DSN.
# --------------------------------------------------------------------------- #

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)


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


@requires_db
def test_provision_key_integration_creates_verifiable_key(
    monkeypatch: pytest.MonkeyPatch,
    engine: Any,
    db_conn: Any,
) -> None:
    """End-to-end: /provision-key mints a row that the MCP resolver can verify."""
    import sqlalchemy as sa

    # KeyResolver and MemoryRepo are imported at module top.

    # Restore real keymint for this test.
    monkeypatch.undo()
    monkeypatch.setattr(
        jwt_verify,
        "verify_token",
        lambda token: _claims(token),
    )

    app = create_app()
    test_client = TestClient(app)

    resp = test_client.post(
        "/provision-key",
        json={"label": "integration", "host": "test-host"},
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    plaintext = body["api_key"]
    key_id = body["key_id"]

    # Row exists with the expected identity.
    row = db_conn.execute(
        sa.text("SELECT key_hash, sub, tenant_origin FROM agents_memory.api_keys WHERE id = :id"),
        {"id": key_id},
    ).first()
    assert row is not None
    assert row.sub == SUB
    assert row.tenant_origin == "provisioned"

    # The plaintext resolves through the real KeyResolver to Identity(sub, sub).
    repo = MemoryRepo.bound(db_conn)
    resolver = KeyResolver(repo)
    identity = resolver.resolve(plaintext)
    assert identity.tenant == SUB
    assert identity.user == SUB

    # Clean up the committed row so later tests see a clean table. The
    # endpoint committed via a separate connection, so we use a fresh
    # connection here (committing the row's DELETE) — leaving db_conn's
    # transaction untouched for the fixture to roll back.
    with engine.connect() as cleanup_conn:
        cleanup_conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE id = :id"),
            {"id": key_id},
        )
        cleanup_conn.commit()
