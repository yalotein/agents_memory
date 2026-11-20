"""HTTP RPC surface parity with the verb registry (no database needed)."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from extensions.auth.apikey import AuthError, Identity
from extensions.custom_services.langchain_agent.error_handlers import add_error_handlers
from extensions.memory import server as server_mod
from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.keyring import Keyring
from extensions.memory.verbs import TOOL_ORDER, arg_specs
from extensions.memory.web_api import create_tools_router

ROOT = Path(__file__).parents[1]
VALID = {"Authorization": "Bearer valid-key"}
BAD = {"Authorization": "Bearer not-a-key"}


class _StubResolver:
    def __init__(self, repo):
        pass

    def resolve(self, presented_key):
        if presented_key != "valid-key":
            raise AuthError("invalid key")
        return Identity(tenant="u", user="u")

    def resolve_workspace(self, identity, workspace_id):
        return identity


@pytest.fixture
def rpc_client(monkeypatch):
    monkeypatch.setattr(server_mod, "KeyResolver", _StubResolver)
    # The catalog route authenticates through index_projection_stats; nothing else touches the repo.
    repo = SimpleNamespace(index_projection_stats=lambda: {"status": "idle"})
    app = FastAPI()
    add_error_handlers(app)
    factory = lambda: server_mod.build_server(repo=repo, keyring=Keyring())
    app.include_router(create_tools_router(_require_identity, factory), prefix="/am/v1")
    return TestClient(app)


def _require_identity(authorization: str | None = Header(None)):
    try:
        return _StubResolver(None).resolve((authorization or "").partition(" ")[2].strip())
    except AuthError as exc:
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED) from exc


def test_rpc_catalog_matches_registry_arguments(rpc_client):
    catalog = {t["name"]: t["input_schema"] for t in rpc_client.get("/am/v1/tools", headers=VALID).json()["tools"]}
    for mcp in TOOL_ORDER:
        assert sorted(catalog[mcp]["properties"]) == sorted(a.name for a in arg_specs(mcp)), mcp


def test_every_verb_has_an_rpc_route(rpc_client):
    for mcp in TOOL_ORDER:
        assert rpc_client.post(f"/am/v1/tools/{mcp}", json={}, headers=BAD).status_code != 404, mcp
    assert rpc_client.post("/am/v1/tools/nope", json={}, headers=VALID).status_code == 404


def test_workbench_is_absent_by_design():
    js = "".join(p.read_text() for p in (ROOT / "extensions/memory/web").rglob("*.js"))
    assert "renderOperation" not in js and "const groups" not in js
