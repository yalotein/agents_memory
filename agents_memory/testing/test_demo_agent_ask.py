"""
Agent-initiated A2A over the wire: real uvicorn processes, real HTTP, no mocks.

An agent calls a peer through its OWN client (``POST /a2a/ask``), so the key it
sends must be its own per-agent key (the receiver verifies it against the
CALLER's key). ``ask_peer`` lets a called agent call onward (alpha -> beta ->
gamma) and the X-Trace-ID must survive every hop.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import yaml

DEMO_DIR = Path(__file__).parent / "demo_agent"
KEYS = {a: f"sk_a2a_{a}_unit_test_key" for a in ("alpha", "beta", "gamma")}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_fleet(tmp_path: Path, can_be_called_by: dict[str, list[str]]):
    ports = {a: _free_port() for a in KEYS}
    cfg = {
        "agents": {
            f"agent_{a}": {"name": a.title(), "host": "127.0.0.1", "port": ports[a]} for a in KEYS
        },
        "acl": {f"agent_{a}": {"can_be_called_by": can_be_called_by[a]} for a in KEYS},
    }
    cfg_path = tmp_path / "agents.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    procs = []
    for a in KEYS:
        env = {
            **os.environ,
            "AGENT_ID": f"agent_{a}",
            "AGENT_NAME": a.title(),
            "A2A_CONFIG_PATH": str(cfg_path),
            "A2A_API_KEY": "invalid-global-key-must-not-be-used",
            **{f"A2A_{k.upper()}_KEY": v for k, v in KEYS.items()},
        }
        procs.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(ports[a]),
                    "--log-level",
                    "warning",
                ],
                cwd=DEMO_DIR,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
    deadline = time.time() + 30
    for a in KEYS:
        while True:
            try:
                httpx.get(f"http://127.0.0.1:{ports[a]}/health", timeout=1).raise_for_status()
                break
            except Exception:
                assert time.time() < deadline, f"agent_{a} did not start"
                time.sleep(0.2)
    return ports, procs


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    ports, procs = _start_fleet(
        tmp_path_factory.mktemp("fleet"),
        {
            "alpha": ["agent_beta", "agent_gamma"],
            "beta": ["agent_alpha", "agent_gamma"],
            "gamma": ["agent_alpha", "agent_beta"],
        },
    )
    yield ports
    for p in procs:
        p.terminate()


@pytest.fixture(scope="module")
def fleet_alpha_denied(tmp_path_factory):
    ports, procs = _start_fleet(
        tmp_path_factory.mktemp("fleet_denied"),
        {"alpha": ["agent_beta"], "beta": ["agent_gamma"], "gamma": ["agent_beta"]},
    )
    yield ports
    for p in procs:
        p.terminate()


def _ask(ports, source, body, trace=None, key=None):
    headers = {"X-Agent-API-Key": key if key is not None else KEYS[source]}
    if trace:
        headers["X-Trace-ID"] = trace
    return httpx.post(
        f"http://127.0.0.1:{ports[source]}/a2a/ask", json=body, headers=headers, timeout=20
    )


def test_agent_initiated_call_alpha_to_beta_succeeds(fleet):
    r = _ask(
        fleet, "alpha", {"target": "agent_beta", "action": "ask_opinion", "params": {}}, "tr-1"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "success"
    assert "Beta" in body["data"]["opinion"]
    assert body["trace_id"] == "tr-1"


def test_chain_alpha_beta_gamma_propagates_trace(fleet):
    inner = {"target": "agent_gamma", "action": "ask_opinion", "params": {}}
    r = _ask(
        fleet, "alpha", {"target": "agent_beta", "action": "ask_peer", "params": inner}, "tr-chain"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "success" and body["trace_id"] == "tr-chain"
    hop = body["data"]
    assert hop["target"] == "agent_gamma" and hop["status"] == "success"
    assert hop["trace_id"] == "tr-chain"
    assert "Gamma" in hop["data"]["opinion"]


def test_denied_pair_is_403(fleet_alpha_denied):
    r = _ask(fleet_alpha_denied, "alpha", {"target": "agent_gamma", "action": "ask_opinion"})
    assert r.status_code == 502
    assert "403" in r.json()["error"]


def test_ask_requires_the_agents_own_key(fleet):
    body = {"target": "agent_beta", "action": "ask_opinion", "params": {}}
    no_key = httpx.post(f"http://127.0.0.1:{fleet['alpha']}/a2a/ask", json=body, timeout=20)
    assert no_key.status_code == 401
    assert (
        _ask(fleet, "alpha", body, key=KEYS["beta"]).status_code == 401
    )  # a peer's key is not alpha's
    assert _ask(fleet, "alpha", body).status_code == 200
