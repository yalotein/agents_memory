"""
Demo Agent /a2a/call endpoint tests.

These tests exercise the demo agent's A2A dispatch via FastAPI's in-process
TestClient (no live network / no fleet required). They focus on the
unknown-action contract: an unrecognized action must yield HTTP 400 with a
``status == "failed"`` body, while known actions keep returning HTTP 200 with
``status == "success"``.

Note: a valid /a2a/call request needs a registered caller key (there is no
prefix bypass), so the ``registered_caller`` fixture registers one for the test.
"""

import pytest
from fastapi.testclient import TestClient

# Importing the app may try to load A2A_CONFIG_PATH; main.py wraps that in a
# try/except that warns and continues, so import is safe without a config file.
import agents_memory.testing.demo_agent.main as demo_main
from agents_memory.testing.demo_agent.main import app

client = TestClient(app)

VALID_HEADERS = {
    "X-Agent-API-Key": "sk_a2a_demo_CHANGEME",
    "X-Request-ID": "req-test-1",
    "X-Caller-Agent": "agent_test_caller",
}


@pytest.fixture(autouse=True)
def registered_caller(monkeypatch):
    # Read at test time: other modules reload demo_main and replace agent_state.
    monkeypatch.setitem(
        demo_main.agent_state.caller_keys, "agent_test_caller", VALID_HEADERS["X-Agent-API-Key"]
    )


def test_unknown_action_returns_400_failed():
    """An unrecognized action must yield HTTP 400 with status == 'failed'."""
    resp = client.post(
        "/a2a/call",
        headers=VALID_HEADERS,
        json={"agent_type": "agent_demo", "action": "does_not_exist", "params": {}},
    )

    assert resp.status_code == 400
    body = resp.json()
    assert body["status"] == "failed"
    assert "does_not_exist" in (body.get("error") or "")


def test_known_action_returns_200_success():
    """A known action (health_check) must keep returning HTTP 200 / success."""
    resp = client.post(
        "/a2a/call",
        headers=VALID_HEADERS,
        json={"agent_type": "agent_demo", "action": "health_check", "params": {}},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert body["data"]["status"] == "healthy"
