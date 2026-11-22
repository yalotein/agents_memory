"""A2A Workbench API authorization, redaction, and peer transport tests."""

import json
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from _repo_test_support import _APP_URL, requires_db
from _teams_api_support import _unseed_team
from fastapi.testclient import TestClient

from agents_memory.memory import accounts, db, keymint, teams
from agents_memory.platform import a2a_web
from agents_memory.platform import app as app_module
from agents_memory.platform.auth import live_principal


@dataclass(frozen=True)
class Principal:
    principal_id: str = "qa-user"
    tenant_id: str = "qa-tenant"
    user_id: str = "qa-user"
    auth_method: str = "api_key"


def _peer(**overrides):
    row = {
        "id": "alpha",
        "name": "Alpha",
        "base_url": "http://127.0.0.1:8010",
        "agent_id": "agent_alpha",
        "api_key": "secret-peer-key",
        "allowed_actions": ["health_check", "ask_peer"],
        "allowed_tenants": ["qa-tenant"],
        "allowed_users": [],
        "allowed_targets": ["agent_beta"],
    }
    row.update(overrides)
    return row


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps([_peer()]))
    app = app_module.create_app()
    app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        Principal(),
        {"sub": "qa-user", "am_api_key": True},
    )
    return TestClient(app)


def test_peer_catalog_is_principal_scoped_and_never_returns_credentials(client):
    response = client.get("/am/v1/a2a/peers")
    assert response.status_code == 200
    assert response.json() == {
        "peers": [{"id": "alpha", "name": "Alpha", "allowed_actions": ["health_check", "ask_peer"]}]
    }
    assert "secret-peer-key" not in response.text
    assert "base_url" not in response.text


def test_peer_catalog_hides_peers_from_other_tenants(monkeypatch, client):
    from agents_memory.auth.principal import Principal as CanonicalPrincipal

    client.app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        CanonicalPrincipal("other-user", "other-tenant", "other-user", "api_key"),
        {"sub": "other-user"},
    )
    assert client.get("/am/v1/a2a/peers").json() == {"peers": []}
    assert client.get("/am/v1/a2a/peers/alpha/skills").status_code == 404


def test_skill_list_is_fetched_from_peer_and_exposes_only_skill_contract(client, monkeypatch):
    async def send(self, request, **kwargs):
        return httpx.Response(
            200,
            json={
                "skills": [
                    {
                        "name": "health_check",
                        "description": "health",
                        "parameters": {},
                        "api_key": "must-not-leak",
                    }
                ]
            },
            request=request,
        )

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)
    response = client.get("/am/v1/a2a/peers/alpha/skills")
    assert response.status_code == 200
    assert response.json()["skills"] == [
        {"name": "health_check", "description": "health", "parameters": {}}
    ]
    assert "must-not-leak" not in response.text
    assert "secret-peer-key" not in response.text


def test_successful_call_returns_correlated_peer_chain_without_server_key(client, monkeypatch):
    captured = {}

    async def send(self, request, **kwargs):
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["json"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "request_id": request.headers["X-Request-ID"],
                "trace_id": request.headers["X-Trace-ID"],
                "agent_id": "agent_alpha",
                "data": {
                    "target": "agent_beta",
                    "status": "success",
                    "trace_id": request.headers["X-Trace-ID"],
                },
            },
            request=request,
        )

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)
    params = {"target": "agent_beta", "action": "health_check"}
    response = client.post(
        "/am/v1/a2a/peers/alpha/calls", json={"action": "ask_peer", "params": params}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["trace_matches"] is True
    assert body["trace_id"] == body["peer_trace_id"]
    assert body["request_id"] == body["peer_request_id"]
    assert body["call_chain"][0]["peer"] == "agent_alpha"
    assert body["result"]["target"] == "agent_beta"
    assert captured["headers"]["X-Agent-API-Key"] == "secret-peer-key"
    assert "secret-peer-key" not in response.text


@pytest.mark.parametrize("peer_status", [401, 403])
def test_peer_wrong_key_and_acl_denials_are_visible_and_traceable(client, monkeypatch, peer_status):
    async def send(self, request, **kwargs):
        return httpx.Response(
            peer_status, json={"detail": "credential/ACL rejected"}, request=request
        )

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)
    response = client.post(
        "/am/v1/a2a/peers/alpha/calls", json={"action": "health_check", "params": {}}
    )
    error = response.json()["error"]
    assert response.status_code == 403 and error["code"] == "PEER_ACL_DENIED"
    assert error["details"]["peer_http_status"] == peer_status
    assert error["details"]["trace_id"]
    assert error["details"]["call_chain"]
    assert "credential/ACL rejected" not in response.text


def test_local_action_acl_rejects_before_peer_call(client, monkeypatch):
    called = False

    async def send(self, request, **kwargs):
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)
    response = client.post(
        "/am/v1/a2a/peers/alpha/calls", json={"action": "ask_opinion", "params": {}}
    )
    assert response.status_code == 403
    assert called is False


def test_call_rejects_oversized_params_and_invalid_peer_url(client, monkeypatch):
    response = client.post(
        "/am/v1/a2a/peers/alpha/calls",
        json={"action": "health_check", "params": {"x": "a" * 17000}},
    )
    assert response.status_code == 413

    for base_url in ("http://peer.example.com", "http://[::1"):
        monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps([_peer(base_url=base_url)]))
        response = client.get("/am/v1/a2a/peers")
        assert (
            response.status_code == 502 and response.json()["error"]["code"] == "PEER_UNAVAILABLE"
        )


def _beta_peer(monkeypatch, respond):
    """Configure peer ``beta`` (action ``echo``); ``respond(request)`` stands in for the peer."""
    peers = [
        _peer(),
        _peer(id="beta", name="Beta", agent_id="agent_beta", allowed_actions=["echo"]),
    ]
    monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps(peers))

    async def send(self, request, **kwargs):
        return respond(request)

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)


@pytest.fixture
def unreachable_peer(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    _beta_peer(monkeypatch, refuse)


@pytest.fixture
def denying_peer(monkeypatch):
    _beta_peer(monkeypatch, lambda request: httpx.Response(403, json={}, request=request))


@pytest.fixture
def mismatching_peer(monkeypatch):
    body = {"status": "success", "request_id": "other", "trace_id": "other", "data": {}}
    _beta_peer(monkeypatch, lambda request: httpx.Response(200, json=body, request=request))


def test_peer_unreachable_is_502(client, unreachable_peer):
    r = client.post("/am/v1/a2a/peers/beta/calls", json={"action": "echo", "params": {}})
    assert r.status_code == 502 and r.json()["error"]["code"] == "PEER_UNAVAILABLE"
    assert r.json()["error"]["details"]["trace_id"]


def test_peer_403_is_peer_acl_denied(client, denying_peer):
    r = client.post("/am/v1/a2a/peers/beta/calls", json={"action": "echo", "params": {}})
    assert r.status_code == 403 and r.json()["error"]["code"] == "PEER_ACL_DENIED"
    details = r.json()["error"]["details"]
    assert details["peer_http_status"] == 403 and details["request_id"] and details["call_chain"]


def test_peer_trace_mismatch_is_502(client, mismatching_peer):
    r = client.post("/am/v1/a2a/peers/beta/calls", json={"action": "echo", "params": {}})
    assert r.status_code == 502 and r.json()["error"]["code"] == "PEER_TRACE_MISMATCH"


def test_peer_skills_unreachable_is_502(client, unreachable_peer):
    r = client.get("/am/v1/a2a/peers/beta/skills")
    assert r.status_code == 502 and r.json()["error"]["code"] == "PEER_UNAVAILABLE"


def test_v1_peer_catalog(client):
    assert client.get("/am/v1/a2a/peers").json()["peers"][0]["id"] == "alpha"


# ---- P8-9: nested ask_peer check, peer body cap, workspace-aware ACL (O5-F7..F9) ----


def test_ask_peer_nested_action_and_target_must_be_allowed():
    peer = {"allowed_actions": ["health_check", "ask_peer"], "allowed_targets": ["agent_beta"]}
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "health_check"})
        is True
    )
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "chat"})
        is False
    )
    assert (
        a2a_web.nested_allowed(
            peer, "ask_peer", {"target": "agent_gamma", "action": "health_check"}
        )
        is False
    )
    assert (
        a2a_web.nested_allowed(peer, "ask_peer", {"target": "agent_beta", "action": "ask_peer"})
        is False
    )
    assert a2a_web.nested_allowed(peer, "health_check", {}) is True


@pytest.fixture
def recording_peer(monkeypatch):
    calls = []

    async def send(self, request, **kwargs):
        calls.append(str(request.url))
        return httpx.Response(200, json={}, request=request)

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)
    return SimpleNamespace(calls=calls)


@pytest.fixture
def peer_returning_bytes(monkeypatch):
    def configure(size: int) -> None:
        async def send(self, request, **kwargs):
            body = b'{"pad": "' + b"a" * size + b'"}'
            return httpx.Response(
                200, headers={"content-type": "application/json"}, content=body, request=request
            )

        monkeypatch.setattr(a2a_web.httpx.AsyncClient, "send", send)

    return configure


def test_nested_chat_is_403(client, recording_peer):
    r = client.post(
        "/am/v1/a2a/peers/alpha/calls",
        json={"action": "ask_peer", "params": {"target": "agent_beta", "action": "chat"}},
    )
    assert (
        r.status_code == 403
        and r.json()["error"]["code"] == "PEER_ACL_DENIED"
        and recording_peer.calls == []
    )


def test_oversized_peer_body_is_502(client, peer_returning_bytes):
    peer_returning_bytes(300_000)
    r = client.post("/am/v1/a2a/peers/alpha/calls", json={"action": "health_check", "params": {}})
    assert r.status_code == 502 and r.json()["error"]["details"]["reason"] == "response_too_large"


@pytest.fixture
def member_client_with_team_peer(monkeypatch):
    """A real member (personal key) of a real team; peer ``alpha`` is allowed for that team only."""
    engine = db.create_engine(_APP_URL, pool_pre_ping=True)
    user = f"sub-a2a-member-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        accounts.ensure_pending(conn, user)
        team = teams.create_team(conn, display_name="a2a-acl", created_by=user)["tenant"]
        personal, _ = keymint.mint_key(conn, sub=user, tenant=user, user=user)
    monkeypatch.setattr(app_module, "_db_engine", lambda: engine)
    monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps([_peer(allowed_tenants=[team])]))
    c = TestClient(app_module.create_app(), headers={"Authorization": f"Bearer {personal}"})
    c.team = team
    try:
        yield c
    finally:
        _unseed_team(engine, team)
        with engine.begin() as conn:
            conn.execute(sa.text(f"DELETE FROM {db.SCHEMA}.api_keys WHERE sub = :u"), {"u": user})
            conn.execute(
                sa.text(f"DELETE FROM {db.SCHEMA}.accounts WHERE user_id = :u"), {"u": user}
            )
        engine.dispose()


@requires_db
def test_acl_follows_selected_workspace(
    member_client_with_team_peer,
):  # peer allowed_tenants == [team]
    c = member_client_with_team_peer
    assert c.get("/am/v1/a2a/peers").json()["peers"] == []
    assert [
        p["id"] for p in c.get("/am/v1/a2a/peers", params={"workspace_id": c.team}).json()["peers"]
    ] == ["alpha"]
