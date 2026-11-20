"""A2A Workbench API authorization, redaction, and peer transport tests."""

import json
from dataclasses import dataclass

import httpx
import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent import a2a_web
from extensions.custom_services.langchain_agent import app as app_module
from extensions.custom_services.langchain_agent.auth import live_principal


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
    response = client.get("/a2a/peers")
    assert response.status_code == 200
    assert response.json() == {
        "peers": [{"id": "alpha", "name": "Alpha", "allowed_actions": ["health_check", "ask_peer"]}]
    }
    assert "secret-peer-key" not in response.text
    assert "base_url" not in response.text


def test_peer_catalog_hides_peers_from_other_tenants(monkeypatch, client):
    from extensions.auth.principal import Principal as CanonicalPrincipal

    client.app.dependency_overrides[live_principal.require_live_principal] = lambda: (
        CanonicalPrincipal("other-user", "other-tenant", "other-user", "api_key"),
        {"sub": "other-user"},
    )
    assert client.get("/a2a/peers").json() == {"peers": []}
    assert client.get("/a2a/peers/alpha/skills").status_code == 404


def test_skill_list_is_fetched_from_peer_and_exposes_only_skill_contract(client, monkeypatch):
    async def get(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"skills": [{"name": "health_check", "description": "health", "parameters": {}, "api_key": "must-not-leak"}]},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "get", get)
    response = client.get("/a2a/peers/alpha/skills")
    assert response.status_code == 200
    assert response.json()["skills"] == [{"name": "health_check", "description": "health", "parameters": {}}]
    assert "must-not-leak" not in response.text
    assert "secret-peer-key" not in response.text


def test_successful_call_returns_correlated_peer_chain_without_server_key(client, monkeypatch):
    captured = {}

    async def post(self, url, **kwargs):
        captured["url"] = str(url)
        captured["headers"] = kwargs["headers"]
        captured["json"] = kwargs["json"]
        return httpx.Response(
            200,
            json={
                "status": "success",
                "request_id": kwargs["headers"]["X-Request-ID"],
                "trace_id": kwargs["headers"]["X-Trace-ID"],
                "agent_id": "agent_alpha",
                "data": {"target": "agent_beta", "status": "success", "trace_id": kwargs["headers"]["X-Trace-ID"]},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "post", post)
    response = client.post("/a2a/call", json={"peer_id": "alpha", "action": "ask_peer", "params": {"target": "agent_beta"}})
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


@pytest.mark.parametrize(
    ("peer_status", "error_code"),
    [(401, "peer_auth_denied"), (403, "peer_acl_denied")],
)
def test_peer_wrong_key_and_acl_denials_are_visible_and_traceable(client, monkeypatch, peer_status, error_code):
    async def post(self, url, **kwargs):
        return httpx.Response(peer_status, json={"detail": "credential/ACL rejected"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "post", post)
    response = client.post("/a2a/call", json={"peer_id": "alpha", "action": "health_check", "params": {}})
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "failed"
    assert body["error_code"] == error_code
    assert body["peer_http_status"] == peer_status
    assert body["trace_id"]
    assert body["call_chain"]
    assert "credential/ACL rejected" not in response.text


def test_local_action_acl_rejects_before_peer_call(client, monkeypatch):
    called = False

    async def post(self, url, **kwargs):
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "post", post)
    response = client.post("/a2a/call", json={"peer_id": "alpha", "action": "ask_opinion", "params": {}})
    assert response.status_code == 403
    assert called is False


def test_call_rejects_oversized_params_and_invalid_peer_url(client, monkeypatch):
    response = client.post("/a2a/call", json={"peer_id": "alpha", "action": "health_check", "params": {"x": "a" * 17000}})
    assert response.status_code == 413

    for base_url in ("http://peer.example.com", "http://[::1"):
        monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps([_peer(base_url=base_url)]))
        response = client.get("/a2a/peers")
        assert response.status_code == 502 and response.json()["error"]["code"] == "PEER_UNAVAILABLE"


def _beta_peer(monkeypatch, respond):
    """Configure peer ``beta`` (action ``echo``); ``respond(url, **kwargs)`` stands in for the peer."""
    peers = [_peer(), _peer(id="beta", name="Beta", agent_id="agent_beta", allowed_actions=["echo"])]
    monkeypatch.setenv("A2A_WEB_PEERS_JSON", json.dumps(peers))

    async def post(self, url, **kwargs):
        return respond(url, **kwargs)

    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "post", post)
    monkeypatch.setattr(a2a_web.httpx.AsyncClient, "get", post)


@pytest.fixture
def unreachable_peer(monkeypatch):
    def refuse(url, **kwargs):
        raise httpx.ConnectError("connection refused", request=httpx.Request("POST", url))

    _beta_peer(monkeypatch, refuse)


@pytest.fixture
def denying_peer(monkeypatch):
    _beta_peer(monkeypatch, lambda url, **kw: httpx.Response(403, json={}, request=httpx.Request("POST", url)))


@pytest.fixture
def mismatching_peer(monkeypatch):
    body = {"status": "success", "request_id": "other", "trace_id": "other", "data": {}}
    _beta_peer(monkeypatch, lambda url, **kw: httpx.Response(200, json=body, request=httpx.Request("POST", url)))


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


def test_root_call_alias_keeps_200_body(client, unreachable_peer):
    r = client.post("/a2a/call", json={"peer_id": "beta", "action": "echo", "params": {}})
    assert r.status_code == 200 and r.json()["error_code"] == "peer_unavailable" and r.headers["deprecation"] == "true"
    assert r.headers["link"] == '</am/v1/a2a/peers/beta/calls>; rel="successor-version"'


def test_v1_peer_catalog(client):
    assert client.get("/am/v1/a2a/peers").json()["peers"][0]["id"] == "alpha"
