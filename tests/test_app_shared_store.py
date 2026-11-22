"""The /tools route and the remote MCP transport share the app's one repo, pool and index (MCQ-07)."""

from __future__ import annotations

import importlib

import httpx
from fastapi.testclient import TestClient

app_module = importlib.import_module("agents_memory.platform.app")


def test_tools_route_and_mcp_transport_share_one_repo_closed_on_shutdown(monkeypatch):
    # Throwaway values: the engine and the index client are built lazily and never connect here.
    monkeypatch.setenv("AGENTS_MEMORY_DSN", "postgresql://u:p@127.0.0.1:9/none")
    monkeypatch.setenv("RAGFLOW_API_KEY", "ragflow-test-key")
    for fn, key in (
        (app_module._db_engine, "_engine"),
        (app_module._memory_repo, "_repo"),
        (app_module._tools_server, "_server"),
    ):
        monkeypatch.delitem(vars(fn), key, raising=False)
    built = []
    real_build = app_module.build_server
    monkeypatch.setattr(
        app_module, "build_server", lambda **kw: built.append(kw) or real_build(**kw)
    )

    with TestClient(app_module.create_app()):
        repo = app_module._memory_repo()
        assert app_module._tools_server() is app_module._tools_server()
        assert app_module._shared_index() is repo._index  # the datasets and retention routes' index
        client = repo._index._client
        assert isinstance(client, httpx.Client) and not client.is_closed

    # One server for the transport, one for the route, both over the one repo; nothing env-built.
    assert [kw["repo"] for kw in built] == [repo, repo]
    assert all(kw["env_credentials"] is False for kw in built)
    assert client.is_closed
    assert vars(app_module._memory_repo).get("_repo") is None
    assert vars(app_module._tools_server).get("_server") is None
