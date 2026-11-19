"""Security contract of the remote browser transport, independent of DB fixtures."""

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.error_handlers import add_error_handlers
from extensions.memory.web_api import create_router

WORKBENCH_APP = Path(__file__).parents[1] / "extensions" / "memory" / "web" / "app.js"
WEB = WORKBENCH_APP.parent


class Server:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if args["api_key"] != "caller-key":
            return [], {"error": {"code": "UNAUTHORIZED", "message": "Invalid key"}}
        return [], {"investigation_id": "test-investigation", "title": args.get("title")}

    async def list_tools(self):
        return [
            SimpleNamespace(
                name="start_investigation",
                description="Create a new investigation in the current scope.",
                inputSchema={
                    "properties": {"title": {"type": "string"}, "api_key": {}, "key_alias": {}},
                    "required": ["title", "api_key"],
                },
            )
        ]


def client():
    server = Server()
    app = FastAPI()
    add_error_handlers(app)
    app.include_router(create_router(lambda: server))
    return TestClient(app), server


def test_missing_header_does_not_fall_back_to_operator_env(monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "operator-key")
    c, server = client()
    assert c.post("/memory/tools/start_investigation", json={"title": "private"}).status_code == 401
    assert server.calls == []


def test_http_body_cannot_select_an_operator_key_or_alias():
    c, server = client()
    for body in [{"key_alias": "owner"}, {"api_key": "operator-key"}]:
        r = c.post(
            "/memory/tools/start_investigation",
            json=body,
            headers={"Authorization": "Bearer caller-key"},
        )
        assert r.status_code == 400
    assert server.calls == []


def test_guard_maps_invalid_key_and_keeps_credentials_out_of_schema():
    c, _ = client()
    assert c.get("/memory/tools", headers={"Authorization": "Bearer bad-key"}).status_code == 401
    r = c.get("/memory/tools", headers={"Authorization": "Bearer caller-key"})
    assert r.status_code == 200
    assert "no-store" in r.headers["cache-control"]
    schema = r.json()["tools"][0]["schema"]
    assert r.json()["tools"][0]["description"] == "Create a new investigation in the current scope."
    assert set(schema["properties"]) == {"title"}
    assert schema["required"] == ["title"]


def test_operation_uses_only_authenticated_header_key():
    c, server = client()
    r = c.post(
        "/memory/tools/start_investigation",
        json={"title": "investigation"},
        headers={"Authorization": "Bearer caller-key"},
    )
    assert r.status_code == 200
    assert server.calls == [
        ("start_investigation", {"title": "investigation", "api_key": "caller-key"})
    ]


def test_malformed_and_oversized_bodies_fail_closed(monkeypatch):
    from extensions.memory import web_api

    c, server = client()
    headers = {"Authorization": "Bearer caller-key"}
    assert c.post("/memory/tools/start_investigation", json=[], headers=headers).status_code == 400
    monkeypatch.setattr(web_api, "MAX_BODY_BYTES", 8)
    assert (
        c.post("/memory/tools/start_investigation", content=b"x" * 9, headers=headers).status_code
        == 413
    )
    assert server.calls == []


def test_workbench_assets_do_not_allow_path_traversal():
    c, _ = client()
    r = c.get("/workbench")
    assert r.status_code == 200
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    icon = c.get("/workbench/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")
    assert c.get("/workbench/secrets.env").status_code == 404
    guide = c.get("/workbench/guide.html")
    assert guide.status_code == 200
    assert "多个账户共享记忆和文档" in guide.text


def test_workbench_renderer_has_no_html_interpretation_sink():
    source = WORKBENCH_APP.read_text()
    unsafe_sinks = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "DOMParser",
        ".srcdoc",
        "eval(",
        "new Function",
    )
    assert not [sink for sink in unsafe_sinks if sink in source]
    assert "node.textContent = text" in source
    assert "byId('status').textContent = message" in source


@pytest.mark.asyncio
async def test_blocking_memory_tool_does_not_block_other_requests():
    started, release = threading.Event(), threading.Event()

    class BlockingServer(Server):
        async def call_tool(self, name, args):
            started.set()
            release.wait(timeout=2)
            return await super().call_tool(name, args)

    app = FastAPI()
    app.include_router(create_router(BlockingServer))

    @app.get("/probe")
    async def probe():
        return {"alive": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as c:
        operation = asyncio.create_task(
            c.post(
                "/memory/tools/start_investigation",
                json={"title": "test"},
                headers={"Authorization": "Bearer caller-key"},
            )
        )
        try:
            await asyncio.wait_for(asyncio.to_thread(started.wait, 1), timeout=1.5)
            assert not operation.done(), "blocking tool ran on the HTTP event loop"
            response = await asyncio.wait_for(c.get("/probe"), timeout=1)
            assert response.json() == {"alive": True}
        finally:
            release.set()
            await operation


def test_workbench_has_no_tool_console():
    app, index = WORKBENCH_APP.read_text(), (WEB / "index.html").read_text()
    for gone in ("workspace-tools", "data-group", "operation-form", "renderOperation",
                 "renderGroup", "renderResult", "const management", "catalog", "a2a", "'/agent'"):
        assert gone not in app and gone not in index, gone
    assert "Account & keys" not in app and "账户与密钥" not in app + index
    assert "api('/memory/tools/list_accessible_workspaces', {})" in app


def test_guide_does_not_describe_the_console():
    guide = (WEB / "guide.html").read_text()
    assert "更多 MCP 工具" not in guide and "记忆工作台里的功能" not in guide and "Agent links" not in guide
