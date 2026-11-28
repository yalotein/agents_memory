"""The demo agents' /chat requires the agent's own key, like /a2a/ask.

G5: `/a2a/ask` already rejects a caller without the agent's own key (401);
`/chat` must not be the unauthenticated side door on the same fleet. The test
builds the demo app in-process (module reload so AGENT_ID/A2A_*_KEY env is
read at import) and checks the three outcomes: no key, wrong key, own key.
"""

from __future__ import annotations

import importlib

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient", reason="needs the agents-memory env")

OWN_KEY = "sk-test-alpha-own-key"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("AGENT_ID", "agent_alpha")
    monkeypatch.setenv("AGENT_NAME", "Alpha")
    monkeypatch.setenv("AGENT_PORT", "8010")
    monkeypatch.setenv("A2A_ALPHA_KEY", OWN_KEY)
    monkeypatch.setenv("A2A_CONFIG_PATH", "/nonexistent/test_agents.yaml")
    monkeypatch.delenv("A2A_API_KEY", raising=False)
    import agents_memory.testing.demo_agent.main as app_module

    app_module = importlib.reload(app_module)
    with fastapi_testclient.TestClient(app_module.app) as c:
        yield c


def test_chat_without_key_is_401(client):
    r = client.post("/chat", json={"message": "hello"})
    assert r.status_code == 401, "POST /chat without X-Agent-API-Key must be rejected"


def test_chat_with_wrong_key_is_401(client):
    r = client.post("/chat", json={"message": "hello"}, headers={"X-Agent-API-Key": "sk-a2a-wrong"})
    assert r.status_code == 401


def test_chat_with_own_key_is_200(client):
    r = client.post("/chat", json={"message": "hello"}, headers={"X-Agent-API-Key": OWN_KEY})
    assert r.status_code == 200
    assert "reply" in r.json()
