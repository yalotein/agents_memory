"""P10-12: the shared-tenant path is retired; the gateway holds no RAGFlow service key (ARCH-02).

Sessions and ``ragflow_tenants`` rows live in the real QA Postgres; RAGFlow and the platform are the
recording MockTransport from ``conftest.py``.
"""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from agents_memory.memory._dsn import APP_DSN_ENV
from agents_memory.platform.gateway import app as gateway_app

ROOT = Path(__file__).resolve().parents[1]
GW = ROOT / "agents_memory/platform/gateway"
ORIGIN = {"Origin": "http://testserver"}
KEYS = "k1:" + base64.b64encode(b"k" * 32).decode()  # the same ring as conftest.VAULT


def test_gateway_never_reads_the_service_key():
    assert not [p.name for p in GW.glob("*.py") if "RAGFLOW_API_KEY" in p.read_text()]


def test_no_service_key_on_state(gateway):
    assert not hasattr(gateway.state, "ragflow_api_key")


def test_every_forward_uses_a_workspace_token(entered):
    for path in ("/api/v1/datasets", "/api/v1/agents", "/api/v1/thumbnails?doc_ids=d1"):
        assert entered.client.get(path).status_code == 200, path
    assert {c.headers["authorization"] for c in entered.ragflow_calls} == {"Bearer tok-a"}


@pytest.fixture
def entered_legacy(entered, tenant_rows):
    """A non-active row while the directory still names a dataset (a legacy or rolled-back binding)."""
    tenant_rows("team_a", "ready", "tok-a")
    return entered


def test_legacy_binding_is_preparing(entered_legacy):
    n = len(entered_legacy.ragflow_calls)
    for method, path in (("GET", "/api/v1/datasets/ds-a/documents"), ("POST", "/api/v1/retrieval")):
        r = entered_legacy.client.request(method, path, json={"question": "q"}, headers=ORIGIN)
        assert r.status_code == 503 and r.json()["error"]["code"] == "WORKSPACE_PREPARING", (
            method,
            path,
        )
    assert len(entered_legacy.ragflow_calls) == n


def test_compose_gateway_has_no_service_key():
    gw = yaml.safe_load((ROOT / "deploy/docker-compose.platform.yml").read_text())["services"][
        "gateway"
    ]["environment"]
    assert "RAGFLOW_API_KEY" not in gw and "AM_RAGFLOW_TOKEN_KEYS" in gw


@pytest.fixture
def gateway_factory(fake_upstream, monkeypatch):
    """A gateway app (no session store) with one setting changed."""
    monkeypatch.delenv(APP_DSN_ENV, raising=False)
    opened = []

    def build(*, token_keys: str = KEYS):
        monkeypatch.setenv("AM_RAGFLOW_TOKEN_KEYS", token_keys)
        opened.append(TestClient(gateway_app.create_app()))
        return SimpleNamespace(client=opened[-1].__enter__())

    yield build
    for client in opened:
        client.__exit__(None, None, None)


@pytest.mark.parametrize("token_keys", ["", "not-a-key-ring"])
def test_healthz_checks_key_ring(gateway_factory, token_keys):
    r = gateway_factory(token_keys=token_keys).client.get("/healthz")
    assert r.status_code == 503 and "token_keys" in r.json()["error"]["details"]["failed"]


def test_healthz_passes_with_key_ring(gateway_factory):
    assert gateway_factory().client.get("/healthz").status_code == 200
