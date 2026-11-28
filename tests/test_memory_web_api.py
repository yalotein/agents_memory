"""Security contract of the remote browser transport, independent of DB fixtures."""

import asyncio
import json
import subprocess
import threading
import tomllib
from fnmatch import fnmatch
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from agents_memory.auth.apikey import AuthError, Identity
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.json_body import MAX_JSON_DEPTH
from agents_memory.memory.server_auth import CALLER_IDENTITY
from agents_memory.memory.web_api import WORKBENCH_ASSETS, create_assets_router, create_tools_router
from agents_memory.platform.error_handlers import add_error_handlers

WORKBENCH_APP = Path(__file__).parents[1] / "agents_memory" / "memory" / "web" / "app.js"
WEB = WORKBENCH_APP.parent


class Resolver:
    def resolve(self, key):
        if key != "caller-key":
            raise AuthError("bad key", reason="unknown")
        return Identity(tenant="u_caller", user="u_caller")


class Server:
    resolver = Resolver()

    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        # The transport authenticates; the tool sees the caller identity, never a key.
        self.calls.append((name, args, CALLER_IDENTITY.get().user))
        return [], {"investigation_id": "test-investigation", "title": args.get("title")}

    async def list_tools(self):
        return [
            SimpleNamespace(
                name="start_investigation",
                description="Create a new investigation in the current scope.",
                inputSchema={
                    "properties": {"title": {"type": "string"}},
                    "required": ["title"],
                },
            )
        ]


def bearer_identity(resolver):
    """The platform's identity dependency, over a stub resolver (no database)."""

    def require_identity(authorization: str | None = Header(None)):
        try:
            return resolver.resolve((authorization or "").partition(" ")[2].strip())
        except AuthError as exc:
            raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED) from exc

    return require_identity


def mount(app, server_factory, resolver):
    app.include_router(create_assets_router())
    app.include_router(
        create_tools_router(bearer_identity(resolver), server_factory), prefix="/am/v1"
    )


def client():
    server = Server()
    app = FastAPI()
    add_error_handlers(app)
    mount(app, lambda: server, Resolver())
    return TestClient(app), server


def test_missing_header_does_not_fall_back_to_operator_env(monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "operator-key")
    c, server = client()
    assert c.post("/am/v1/tools/start_investigation", json={"title": "private"}).status_code == 401
    assert server.calls == []


def test_http_body_cannot_select_an_operator_key_or_alias():
    from agents_memory.memory.server import build_server

    app = FastAPI()
    add_error_handlers(app)
    mount(app, lambda: build_server(repo=object()), Resolver())  # rejected before any tool runs
    for arg, value in [("key_alias", "owner"), ("api_key", "operator-key")]:
        r = TestClient(app).post(
            "/am/v1/tools/start_investigation",
            json={"title": "t", arg: value},
            headers={"Authorization": "Bearer caller-key"},
        )
        assert r.status_code == 400 and value not in r.text
        assert r.json()["error"]["details"] == {
            "fields": [{"field": arg, "reason": "unknown_argument"}]
        }


def test_guard_maps_invalid_key_and_keeps_credentials_out_of_schema():
    c, _ = client()
    assert c.get("/am/v1/tools", headers={"Authorization": "Bearer bad-key"}).status_code == 401
    r = c.get("/am/v1/tools", headers={"Authorization": "Bearer caller-key"})
    assert r.status_code == 200
    assert "no-store" in r.headers["cache-control"]
    schema = r.json()["tools"][0]["input_schema"]
    assert r.json()["tools"][0]["description"] == "Create a new investigation in the current scope."
    assert set(schema["properties"]) == {"title"}
    assert schema["required"] == ["title"]


def test_operation_uses_only_authenticated_header_key():
    c, server = client()
    r = c.post(
        "/am/v1/tools/start_investigation",
        json={"title": "investigation"},
        headers={"Authorization": "Bearer caller-key"},
    )
    assert r.status_code == 200
    assert server.calls == [("start_investigation", {"title": "investigation"}, "u_caller")]


def test_malformed_and_oversized_bodies_fail_closed(monkeypatch):
    from agents_memory.memory import web_api

    c, server = client()
    headers = {"Authorization": "Bearer caller-key"}
    assert c.post("/am/v1/tools/start_investigation", json=[], headers=headers).status_code == 400
    monkeypatch.setattr(web_api, "MAX_BODY_BYTES", 8)
    assert (
        c.post("/am/v1/tools/start_investigation", content=b"x" * 9, headers=headers).status_code
        == 413
    )
    assert server.calls == []


def test_a_body_nested_past_the_parser_depth_is_a_400_like_a_malformed_one():
    """Valid JSON, within the body limit, nested far deeper than the parser takes. ``json.loads``
    raised ``RecursionError``, which the route's handler for a malformed body did not catch, so
    the tools RPC answered 500 INTERNAL_ERROR (and logged an error line) where ``{not json``
    answers 400. The sign-in route and the gateway answer 400 to the same body."""
    c, server = client()
    deep = b"[" * 100_000 + b"]" * 100_000

    answered = c.post(
        "/am/v1/tools/start_investigation",
        content=deep,
        headers={"Authorization": "Bearer caller-key", "Content-Type": "application/json"},
    )

    assert answered.status_code == 400
    assert answered.json()["error"]["code"] == "VALIDATION_ERROR"
    assert answered.json()["error"]["details"] == {
        "fields": [{"field": "body", "reason": "json_object"}]
    }
    assert server.calls == []


def test_an_argument_value_nested_too_deep_never_reaches_the_tool():
    """The bound the MCP mount keeps too. The parser takes a value nested tens of thousands deep,
    and the interpreter cannot ``repr`` one that deep, which is where a validator's own error
    report gives up. So the depth is bounded here, before any tool sees the value."""
    c, server = client()
    too_deep = b"[" * (MAX_JSON_DEPTH + 1) + b"1" + b"]" * (MAX_JSON_DEPTH + 1)

    answered = c.post(
        "/am/v1/tools/start_investigation",
        content=b'{"title":' + too_deep + b"}",
        headers={"Authorization": "Bearer caller-key", "Content-Type": "application/json"},
    )

    assert answered.status_code == 400
    assert answered.json()["error"]["code"] == "VALIDATION_ERROR"
    assert answered.json()["error"]["details"] == {
        "fields": [{"field": "body", "reason": "json_object"}]
    }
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
    slash = c.get("/workbench/", follow_redirects=False)  # issue 2026-11-20 trailing slash
    assert slash.status_code == 200 and slash.text == r.text
    guide = c.get("/workbench/guide.html")
    assert guide.status_code == 200
    assert 'id="guide-zh-team"' in guide.text and 'id="guide-en-team"' in guide.text


def test_workbench_assets_are_exactly_the_shipped_files():
    shipped = {p.relative_to(WEB).as_posix() for p in WEB.rglob("*") if p.is_file()} - {
        "index.html",
        "package.json",
    }
    assert set(WORKBENCH_ASSETS) == shipped
    c, _ = client()
    assert all(c.get(f"/workbench/{a}").status_code == 200 for a in shipped)
    assert (
        c.get("/workbench/package.json").status_code == 404
        and c.get("/workbench/../secrets.env").status_code == 404
    )
    assert '<script type="module" src="/workbench/app.js"></script>' in c.get("/workbench").text
    assert (
        "frame-ancestors 'none'"
        in c.head("/workbench/locales/zh.json").headers["content-security-policy"]
    )


def test_workbench_never_mints_keys_and_marks_its_calls():
    src = "".join(p.read_text() for p in WEB.rglob("*.js"))
    assert "/provision-key" not in src and "amUiLanguage" not in src
    assert "'X-AM-Workbench': '1'" in (WEB / "api.js").read_text()


@pytest.mark.asyncio
async def test_blocking_memory_tool_does_not_block_other_requests():
    started, release = threading.Event(), threading.Event()

    class BlockingServer(Server):
        async def call_tool(self, name, args):
            started.set()
            release.wait(timeout=2)
            return await super().call_tool(name, args)

    app = FastAPI()
    mount(app, BlockingServer, Resolver())

    @app.get("/probe")
    async def probe():
        return {"alive": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as c:
        operation = asyncio.create_task(
            c.post(
                "/am/v1/tools/start_investigation",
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
    app = "".join(p.read_text() for p in WEB.rglob("*.js"))
    index = (WEB / "index.html").read_text()
    for gone in (
        "workspace-tools",
        "data-group",
        "operation-form",
        "renderOperation",
        "renderGroup",
        "renderResult",
        "const management",
        "catalog",
        "a2a",
        "'/agent'",
    ):
        assert gone not in app and gone not in index, gone
    assert "Account & keys" not in app and "账户与密钥" not in app + index
    assert "api('/am/v1/workspaces')" in app


def test_guide_does_not_describe_the_console():
    guide = (WEB / "guide.html").read_text()
    assert (
        "更多 MCP 工具" not in guide
        and "记忆工作台里的功能" not in guide
        and "Agent links" not in guide
    )


@pytest.fixture
def real_server_client(monkeypatch):
    """The production router factory over a DB-free server with a stub resolver."""
    from agents_memory.auth.apikey import AuthError, Identity
    from agents_memory.memory import server as server_mod
    from agents_memory.memory import web_api

    class Resolver:
        def __init__(self, _repo):
            pass

        def resolve(self, key):
            if key != "sk_am_operator":
                raise AuthError("bad key", reason="unknown")
            return Identity(tenant="u_operator", user="u_operator")

        def resolve_workspace(self, identity, _workspace_id):
            return identity

    monkeypatch.setattr(server_mod, "KeyResolver", Resolver)
    built = []
    monkeypatch.setattr(
        web_api,
        "build_server",
        lambda **kw: built.append(server_mod.build_server(repo=object(), **kw)) or built[-1],
    )
    app = FastAPI()
    add_error_handlers(app)
    mount(app, None, Resolver(None))
    c = TestClient(app)
    c.built = built
    return c


def test_http_transport_never_uses_env_key(monkeypatch, real_server_client):
    from agents_memory.memory.verbs import tool_result

    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "sk_am_operator")
    assert real_server_client.post("/am/v1/tools/recall_latest", json={}).status_code == 401
    assert (
        real_server_client.post(
            "/am/v1/tools/recall_latest", json={}, headers={"Authorization": "Bearer sk_am_other"}
        ).status_code
        == 401
    )
    real_server_client.get(
        "/am/v1/tools", headers={"Authorization": "Bearer sk_am_operator"}
    )  # builds the server
    (server,) = real_server_client.built
    out = tool_result(asyncio.run(server.call_tool("recall_memory", {})))
    assert out["error"]["code"] == "UNAUTHORIZED"


def _call_with(exc: Exception):
    """One tool call whose server raises ``exc`` (the server is a stub; no DB is involved)."""

    class Raising(Server):
        async def call_tool(self, name, args):
            raise exc

    app = FastAPI()
    add_error_handlers(app)
    mount(app, Raising, Resolver())
    return TestClient(app).post(
        "/am/v1/tools/start_investigation",
        json={"title": "t"},
        headers={"Authorization": "Bearer caller-key"},
    )


def test_raw_tool_error_is_500_internal_error():
    # Argument errors come back from the server as VALIDATION_ERROR envelopes (MIFC-02);
    # a ToolError that still escapes is unexpected.
    from mcp.server.fastmcp.exceptions import ToolError

    r = _call_with(ToolError("bad"))
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"


def test_runtime_error_is_503_store_unavailable():
    r = _call_with(RuntimeError("AGENTS_MEMORY_DSN is not set"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"


def test_unexpected_failure_is_500_and_logged(caplog):
    r = _call_with(KeyError("x"))
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "memory tool" in caplog.text and r.json()["error"]["request_id"] in caplog.text


def test_team_screens_ship_and_use_no_invite_flow():
    names = ("signin.js", "workspaces.js", "team.js", "password.js")
    assert {f"screens/{n}" for n in names} <= WORKBENCH_ASSETS
    src = "".join((WEB / "screens" / n).read_text() for n in names)
    assert "/invites" not in src and "/provision-key" not in src and "confirmDialog(" in src


def test_build_locator_assembles_page_and_offsets():
    script = (
        "import { buildLocator } from './screens/annotations.js';"
        "const out = [buildLocator({}), buildLocator({page: '2'}), buildLocator({page: '2', "
        "start_offset: '15', end_offset: '28'})];"
        "for (const bad of [{start_offset: '3'}, {start_offset: '9', end_offset: '3'}]) {"
        " try { buildLocator(bad); out.push('accepted'); } catch (e) { out.push(e.message); } }"
        "console.log(JSON.stringify(out));"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=WEB,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(run.stdout) == [
        None,
        {"page": 2},
        {"page": 2, "start_offset": 15, "end_offset": 28},
        "annotations.offsetsTogether",
        "annotations.offsetsOrder",
    ]


def test_annotations_tell_not_set_up_and_preparing_apart_from_an_outage():
    # A minimal DOM: enough for el() to build nodes whose class, text and children we read back.
    script = (
        "const make = (tag) => ({ tag, kids: [], attrs: {}, className: '',"
        " setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {}, append(...c) { this.kids.push(...c); } });"
        "globalThis.document = { createElement: make, createElementNS: (ns, tag) => make(tag) };"
        "globalThis.location = { hash: '' };"
        "const { unavailableNotice } = await import('./screens/annotations.js');"
        "const txt = (n) => (typeof n === 'string' ? n : n.textContent || n.kids.map(txt).filter(Boolean).join('|'));"
        "const show = (n) => ({ cls: n.className, text: txt(n), href: n.kids[0]?.attrs?.href || null });"
        "console.log(JSON.stringify(['RAGFLOW_UNCONFIGURED', 'WORKSPACE_PREPARING', 'RAGFLOW_UNAVAILABLE']"
        ".map((c) => show(unavailableNotice(c)))));"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=WEB,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(run.stdout) == [
        {"cls": "note", "text": "annotations.unconfigured ", "href": "/workbench/guide.html"},
        {"cls": "note", "text": "annotations.preparing", "href": None},
        {
            "cls": "alert",
            "text": "common.error|error.unavailable|common.retry",
            "href": None,
        },  # octagon, word, Retry
    ]


def test_old_browser_e2e_is_gone():
    root = Path(__file__).parents[1]
    assert not (root / "scripts/ci/run_workbench_browser_e2e.py").exists()
    assert not (root / "scripts/ci/run_workbench_model_session_e2e.py").exists()


def test_content_screens_ship():
    names = ("annotations.js", "memory.js", "keys.js")
    assert {f"screens/{n}" for n in names} <= WORKBENCH_ASSETS


def test_datasets_screen_is_served():
    c, _ = client()
    assert "screens/datasets.js" in WORKBENCH_ASSETS
    assert c.get("/workbench/screens/datasets.js").status_code == 200
    subprocess.run(["node", "--check", str(WEB / "screens" / "datasets.js")], check=True)
    src = (WEB / "screens" / "datasets.js").read_text()
    # The Documents tab of the workspace home (MUI-08) renders it; it is no longer a dialog on the card.
    assert "export async function render(" in src and "export function displayName(" in src
    assert "'./screens/datasets.js', { workspace: 'documents' }" in (WEB / "app.js").read_text()
    assert "dataset_id" in (WEB / "screens" / "annotations.js").read_text()


def test_tokens_fonts_and_theme_boot_are_served_and_shipped():  # row 10.3: the CSP is default-src 'self'
    c, _ = client()
    for asset, kind in (
        ("tokens.css", "text/css"),
        ("theme-boot.js", "javascript"),
        ("icons.js", "javascript"),
        ("fonts/inter-regular.woff2", "font/woff2"),
        ("fonts/space-grotesk-bold.woff2", "font/woff2"),
    ):
        response = c.get(f"/workbench/{asset}")
        assert response.status_code == 200 and kind in response.headers["content-type"], asset
    patterns = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["tool"][
        "setuptools"
    ]["package-data"]
    shipped = patterns["agents_memory.memory"]
    for asset in WORKBENCH_ASSETS:
        assert any(
            fnmatch(f"web/{asset}", pattern) and asset.count("/") == pattern.count("/") - 1
            for pattern in shipped
        ), asset
