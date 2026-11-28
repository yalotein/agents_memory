"""
Demo Agent A2A per-caller auth + ACL tests (P3 runtime hardening).

These tests prove the hardened ``/a2a/call`` contract and the single-source
skills wiring, all in-process via FastAPI's TestClient (no live fleet):

  * unknown caller                                   -> HTTP 401
  * known caller, wrong key                          -> HTTP 401
  * known caller, correct key, ACL-forbidden action  -> HTTP 403
  * known caller, correct key, ACL-forbidden target  -> HTTP 403
  * known caller, correct key, allowed action        -> HTTP 200
  * skills drift guard: /a2a/skills set == canonical source

The demo agent builds its module-level ``agent_state`` (and ``app``) at import
time from environment + ``A2A_CONFIG_PATH``. To exercise *configured* mode we
write a temp config yaml, set per-agent ``A2A_*_KEY`` env vars, then reload the
module so a fresh, consistent (app, agent_state) pair is constructed.
"""

import importlib
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import agents_memory.testing.demo_agent.main as demo_main
from agents_memory.testing.a2a_skills_contract import get_demo_a2a_skill_names
from agents_memory.testing.demo_agent import demo_state

# Target agent identity for the configured-mode tests.
TARGET_AGENT_ID = "agent_alpha"
TARGET_KEY = "sk_a2a_alpha_placeholder"  # expected key for THIS agent
CALLER_AGENT_ID = "agent_beta"
CALLER_KEY = "sk_a2a_beta_placeholder"  # expected key for the caller
GAMMA_AGENT_ID = "agent_gamma"
GAMMA_KEY = "sk_a2a_gamma_placeholder"

# Config: alpha may be called only by beta, and only for the `health_check`
# action. gamma is a registered caller but NOT permitted to call alpha (target
# ACL -> 403). `ask_opinion` is a *dispatchable* action that is NOT in alpha's
# allowed_actions, so it exercises the action-level ACL -> 403.
TEST_CONFIG = {
    "version": "1.0",
    "agents": {
        TARGET_AGENT_ID: {
            "name": "Alpha",
            "host": "agent-alpha",
            "port": 8000,
            "capabilities": ["chat", "ask_opinion"],
        },
        CALLER_AGENT_ID: {
            "name": "Beta",
            "host": "agent-beta",
            "port": 8000,
            "capabilities": ["chat", "ask_opinion"],
        },
        GAMMA_AGENT_ID: {
            "name": "Gamma",
            "host": "agent-gamma",
            "port": 8000,
            "capabilities": ["chat", "ask_opinion"],
        },
    },
    "acl": {
        TARGET_AGENT_ID: {
            "can_be_called_by": [CALLER_AGENT_ID],  # gamma intentionally excluded
            "allowed_actions": ["health_check", "chat"],  # ask_opinion excluded
        },
    },
}


@pytest.fixture()
def configured_client(tmp_path, monkeypatch):
    """Reload the demo agent in *configured* mode and return a TestClient.

    Per-caller keys are sourced from per-agent ``A2A_<SUFFIX>_KEY`` env vars
    (the same scheme deploy/docker-compose.test.yml uses), so this also proves the env
    -> key-map wiring. The temp yaml supplies the agents + ACL.
    """
    cfg_path = tmp_path / "agents.yaml"
    cfg_path.write_text(yaml.safe_dump(TEST_CONFIG), encoding="utf-8")

    monkeypatch.setenv("AGENT_ID", TARGET_AGENT_ID)
    monkeypatch.setenv("AGENT_NAME", "Alpha")
    monkeypatch.setenv("A2A_CONFIG_PATH", str(cfg_path))
    # Per-caller key map comes from these env vars (agent_alpha -> A2A_ALPHA_KEY).
    monkeypatch.setenv("A2A_ALPHA_KEY", TARGET_KEY)
    monkeypatch.setenv("A2A_BETA_KEY", CALLER_KEY)
    monkeypatch.setenv("A2A_GAMMA_KEY", GAMMA_KEY)

    module = importlib.reload(demo_main)
    try:
        # Sanity: configured mode is active and the key map was built from env.
        assert module.agent_state.auth_configured() is True
        assert module.agent_state.caller_keys[CALLER_AGENT_ID] == CALLER_KEY
        assert module.agent_state.caller_keys[GAMMA_AGENT_ID] == GAMMA_KEY
        assert module.agent_state.acl_configured is True
        yield TestClient(module.app)
    finally:
        # Restore the default (unconfigured) module state for other test files.
        for var in (
            "AGENT_ID",
            "AGENT_NAME",
            "A2A_CONFIG_PATH",
            "A2A_ALPHA_KEY",
            "A2A_BETA_KEY",
            "A2A_GAMMA_KEY",
        ):
            monkeypatch.delenv(var, raising=False)
        importlib.reload(demo_main)


def _headers(caller, key, request_id="req-auth-1"):
    return {
        "X-Agent-API-Key": key,
        "X-Request-ID": request_id,
        "X-Caller-Agent": caller,
    }


def _call(client, caller, key, action, params=None):
    return client.post(
        "/a2a/call",
        headers=_headers(caller, key),
        json={"agent_type": TARGET_AGENT_ID, "action": action, "params": params or {}},
    )


# ----------------------------- auth (401) --------------------------------


def test_unknown_caller_returns_401(configured_client):
    """A caller with no registered key is rejected (configured/strict mode)."""
    resp = _call(configured_client, "agent_unknown", "sk_a2a_unknown_placeholder", "health_check")
    assert resp.status_code == 401


def test_known_caller_wrong_key_returns_401(configured_client):
    """A registered caller presenting the wrong key is rejected."""
    resp = _call(configured_client, CALLER_AGENT_ID, "sk_a2a_wrong_placeholder", "health_check")
    assert resp.status_code == 401


# ----------------------------- ACL (403) ---------------------------------


def test_correct_key_forbidden_action_returns_403(configured_client):
    """Valid key but an action outside the agent's allowlist -> 403."""
    resp = _call(configured_client, CALLER_AGENT_ID, CALLER_KEY, "ask_opinion", {"question": "hi"})
    assert resp.status_code == 403


def test_correct_key_forbidden_target_returns_403(configured_client):
    """Valid caller key but caller not permitted to call this target -> 403."""
    # gamma has a valid key but is not in alpha's can_be_called_by.
    resp = _call(configured_client, GAMMA_AGENT_ID, GAMMA_KEY, "health_check")
    assert resp.status_code == 403


# ----------------------------- allowed (200) -----------------------------


def test_correct_key_allowed_action_returns_200(configured_client):
    """Valid key + allowed caller + allowed action -> 200 / success."""
    resp = _call(configured_client, CALLER_AGENT_ID, CALLER_KEY, "health_check")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert body["data"]["status"] == "healthy"


def test_unknown_action_still_400_when_authorized(configured_client):
    """P2 contract preserved: an authorized but unknown action -> 400 failed.

    `chat` is allowed by the ACL, so this proves the unknown-action 400 path is
    reachable *after* auth/ACL succeed (here we send an action that is in the
    allowlist but not dispatched). We add `does_not_exist` to the allowlist via
    a direct override so it passes ACL and reaches the dispatcher.
    """
    # Allow the bogus action through ACL so we reach the dispatcher's 400 path.
    state = configured_client.app  # noqa: F841 (kept for clarity)
    import agents_memory.testing.demo_agent.main as m

    m.agent_state.allowed_actions.add("does_not_exist")
    try:
        resp = _call(configured_client, CALLER_AGENT_ID, CALLER_KEY, "does_not_exist")
        assert resp.status_code == 400
        assert resp.json()["status"] == "failed"
    finally:
        m.agent_state.allowed_actions.discard("does_not_exist")


# --------------------------- skills drift guard --------------------------


def test_skills_endpoint_matches_canonical_source(configured_client):
    """The /a2a/skills set must be a subset of (== or fewer than) the canonical
    source in agents_memory/testing/a2a_skills_contract.py — proving a single
    source of truth."""
    resp = configured_client.get("/a2a/skills")
    assert resp.status_code == 200
    endpoint_names = {s["name"] for s in resp.json()["skills"]}
    canonical_names = get_demo_a2a_skill_names()

    assert endpoint_names, "skills endpoint returned no skills"
    assert endpoint_names <= canonical_names, (
        f"endpoint skills {endpoint_names} drifted from canonical {canonical_names}"
    )
    # The demo currently mirrors the full canonical set exactly.
    assert endpoint_names == canonical_names


def test_skills_endpoint_does_not_mutate_canonical_source():
    """Mutating a response object must not corrupt the canonical skill list."""
    from agents_memory.testing.a2a_skills_contract import DEMO_A2A_SKILLS, get_demo_a2a_skills

    before = len(DEMO_A2A_SKILLS)
    skills = get_demo_a2a_skills()
    skills.append({"name": "injected", "description": "x", "parameters": {}})
    skills[0]["name"] = "tampered"
    assert len(DEMO_A2A_SKILLS) == before
    assert DEMO_A2A_SKILLS[0]["name"] != "tampered"


# ------------- P8-9: no placeholder keys, registered external callers -------------

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config" / "test_agents.yaml"
_REPO = object()


@pytest.fixture()
def load_state(monkeypatch, tmp_path):
    """Build a fresh ``AgentState``; ``config=None`` means no config file, the default is the repo yaml."""

    def load(agent_id: str, config=_REPO):
        monkeypatch.setenv("AGENT_ID", agent_id)
        path = REPO_CONFIG if config is _REPO else tmp_path / "absent.yaml"
        if config not in (None, _REPO):
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
        monkeypatch.setenv("A2A_CONFIG_PATH", str(path))
        return demo_state.AgentState()

    return load


def test_no_sk_test_key_and_no_prefix_bypass(monkeypatch, load_state):
    for v in ("A2A_ALPHA_KEY", "A2A_API_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY"):
        monkeypatch.delenv(v, raising=False)
    st = load_state(agent_id="agent_alpha", config=None)
    assert st.verify_caller("agent_alpha", "sk_test_key") is False
    assert st.verify_caller("agent_x", "sk_a2a_anything_CHANGEME") is False


def test_external_caller_registered_from_env(monkeypatch, load_state):
    monkeypatch.setenv("A2A_WEB_KEY", "sk_a2a_web_CHANGEME")
    st = load_state(agent_id="agent_alpha")  # the repo config/test_agents.yaml
    assert st.verify_caller("agent_web", "sk_a2a_web_CHANGEME") and st.caller_allowed("agent_web")
    assert "agent_web" not in st.other_agents
