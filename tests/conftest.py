"""Gateway fixtures: one recording MockTransport serves platform.test and ragflow.test."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.gateway import app as gateway_app

ACCOUNT_ID = "u_a"
CHAT_MARKER = f"[agents-memory-owner:{hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:24]}]"
SEARCH_MARKER = f"[agents-memory-search-owner:{hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:24]}]"
OWNED_SEARCH = {"id": "s-a", "description": f"{SEARCH_MARKER}\nmine", "search_config": {"kb_ids": ["ds-a"]}}
OWNED_CHAT = {"id": "chat-a", "name": "c", "description": f"{CHAT_MARKER}\nmine", "dataset_ids": ["ds-a"]}


class _Body(httpx.AsyncByteStream):
    # A real async stream: the gateway forwards with aiter_raw(), which a pre-read body refuses.
    def __init__(self, data: bytes):
        self.data = data

    async def __aiter__(self):
        yield self.data


def _json(payload) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "application/json"}, stream=_Body(json.dumps(payload).encode()))


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html><head></head><body>application shell</body></html>")
    (tmp_path / "conf.json").write_text('{"appName":"RAGFlow"}')
    monkeypatch.setenv("AM_RAGFLOW_WEB_DIST", str(tmp_path))
    monkeypatch.setenv("AM_PLATFORM_URL", "http://platform.test")
    monkeypatch.setenv("RAGFLOW_BASE_URL", "http://ragflow.test")
    monkeypatch.setenv("RAGFLOW_API_KEY", "ragflow-service-key")
    directory = [{"workspace_id": "team_a", "name": "Team A", "dataset_id": "ds-a"}]
    platform_calls: list[httpx.Request] = []
    ragflow_calls: list[httpx.Request] = []
    searches: dict[str, dict] = {}

    def platform(request: httpx.Request) -> httpx.Response:
        platform_calls.append(request)
        route = (request.method, request.url.path)
        if route == ("POST", "/memory/tools/list_accessible_workspaces"):
            return _json({"workspaces": directory})
        if route == ("POST", "/memory/tools/corpus_documents"):
            return _json({"dataset_id": "ds-a"})
        if route == ("GET", "/tenant"):
            return _json({"tenant_id": ACCOUNT_ID})
        return _json({})

    def ragflow(request: httpx.Request) -> httpx.Response:
        ragflow_calls.append(request)
        route = (request.method, request.url.path)
        if route == ("GET", "/api/v1/datasets/ds-a/documents"):
            docs = [{"id": "doc-a", "thumbnail": "/api/v1/documents/images/img-a"}]
            return _json({"code": 0, "data": {"docs": docs, "total": 1}})
        if route == ("GET", "/api/v1/chats"):
            return _json({"code": 0, "data": {"chats": [dict(OWNED_CHAT)], "total": 1}})
        if route == ("GET", "/api/v1/chats/chat-a"):
            return _json({"code": 0, "data": dict(OWNED_CHAT)})
        if request.method == "GET" and request.url.path.removeprefix("/api/v1/searches/") in searches:
            return _json({"code": 0, "data": dict(searches[request.url.path.removeprefix("/api/v1/searches/")])})
        return _json({"code": 0, "data": {}})

    def upstream(request: httpx.Request) -> httpx.Response:
        return platform(request) if request.url.host == "platform.test" else ragflow(request)

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway_app.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs),
    )
    with TestClient(gateway_app.create_app()) as client:
        yield SimpleNamespace(
            client=client,
            platform_calls=platform_calls,
            ragflow_calls=ragflow_calls,
            directory=directory,
            searches=searches,
            entry_response=None,
            cookie_value=None,
        )


@pytest.fixture
def entered(gateway):
    response = gateway.client.post(
        "/workbench/session",
        json={"workspace_id": "team_a"},
        headers={"Authorization": "Bearer am-key-a", "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    gateway.entry_response = response
    gateway.cookie_value = gateway.client.cookies.get("am_workspace_session")
    return gateway


@pytest.fixture
def entered_with_owned_search(entered):
    entered.searches["s-a"] = OWNED_SEARCH
    return entered
