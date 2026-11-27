"""MCP, HTTP RPC, CLI and Workbench surface parity, read from the real artefacts (no database needed)."""

import argparse
import asyncio
import json
import os
import re
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from mcp.types import CallToolRequest, CallToolRequestParams

from agents_memory.auth.apikey import AuthError, Identity
from agents_memory.memory import server as server_mod
from agents_memory.memory.cli.tree import GLOBAL_DESTS, build_parser
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.keyring import Keyring
from agents_memory.memory.server_auth import acting_as
from agents_memory.memory.verbs import TOOL_ORDER, VERBS, arg_specs
from agents_memory.memory.web_api import create_tools_router
from agents_memory.platform.error_handlers import add_error_handlers

ROOT = Path(__file__).parents[1]
PARITY_DOC = ROOT / "docs/architecture/tool-surface-parity.md"
SCHEMA_GOLDEN = ROOT / "tests/tool_schemas.golden.json"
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
    catalog = {
        t["name"]: t["input_schema"]
        for t in rpc_client.get("/am/v1/tools", headers=VALID).json()["tools"]
    }
    for mcp in TOOL_ORDER:
        assert sorted(catalog[mcp]["properties"]) == sorted(a.name for a in arg_specs(mcp)), mcp


def test_every_verb_has_an_rpc_route(rpc_client):
    # Authenticated, so the handler's route check runs; a known tool may still fail on its arguments.
    for mcp in TOOL_ORDER:
        r = rpc_client.post(f"/am/v1/tools/{mcp}", json={}, headers=VALID)
        assert (r.json().get("error") or {}).get("code") != "UNKNOWN_TOOL", mcp
    r = rpc_client.post("/am/v1/tools/nope", json={}, headers=VALID)
    assert r.status_code == 404 and r.json()["error"]["code"] == "UNKNOWN_TOOL"


def _strip_prose(node):
    """A schema without the description/title prose (those are reworded freely)."""
    if isinstance(node, dict):
        return {k: _strip_prose(v) for k, v in node.items() if k not in ("description", "title")}
    if isinstance(node, list):
        return [_strip_prose(v) for v in node]
    return node


def test_tool_input_schemas_match_golden(rpc_client):
    # Names, types, required marks, enums, bounds and defaults of every tool, as HTTP serves them.
    tools = rpc_client.get("/am/v1/tools", headers=VALID).json()["tools"]
    live = {t["name"]: _strip_prose(t["input_schema"]) for t in tools}
    if os.environ.get("AM_WRITE_SCHEMA_GOLDEN"):
        SCHEMA_GOLDEN.write_text(
            json.dumps(live, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
        )
    assert list(live) == list(TOOL_ORDER)
    assert live == json.loads(SCHEMA_GOLDEN.read_text()), (
        "a tool schema changed: review it, then rerun with AM_WRITE_SCHEMA_GOLDEN=1"
    )


def test_workbench_tool_calls_match_schemas():
    """Every ``callTool('name', {keys})`` in the Workbench names a tool and only its arguments."""
    calls = []
    for path in sorted((ROOT / "agents_memory/memory/web").rglob("*.js")):
        for name, body in re.findall(
            r"callTool\('(\w+)',\s*\{(.*?)\}\)", path.read_text(), re.DOTALL
        ):
            # Object keys, shorthand included; `...spread` entries carry no literal key.
            keys = re.findall(r"(?:^|[{,])\s*(\w+)\s*(?=[:,}]|$)", body)
            calls.append((path.name, name, keys))
    assert len(calls) >= 10, calls  # the regex still finds the screens' calls
    for file, name, keys in calls:
        assert name in TOOL_ORDER, (file, name)
        assert set(keys) <= {a.name for a in arg_specs(name)}, (file, name, keys)


def test_cli_control_routes_exist_on_the_platform():
    """Every control verb the CLI sends (method and path) is a route the platform serves."""
    from agents_memory.memory.cli.remote import ROUTES
    from agents_memory.platform.app import create_app

    served = {
        (m.upper(), re.sub(r"\{[^}/]+\}", "[^/]+", path))
        for path, ops in create_app().openapi()["paths"].items()
        for m in ops
    }

    class Args:
        def __getattr__(self, _name):
            return "x1"

    for verb_id, route in ROUTES.items():
        method, path, _body = route(Args(), SimpleNamespace(workspace="ws1"))
        path = "/am/v1" + path.split("?")[0]
        assert any(m == method and re.fullmatch(p, path) for m, p in served), (
            verb_id,
            method,
            path,
        )


def _without_request_id(body):
    """The whole envelope as one text, apart from ``error.request_id`` (NEW-698).

    That id is random (a UUID), so it can hold the characters of a short value by chance: ``abc``
    was read inside ``...-8abc-1ed6...`` in the gate of 2026-11-28, and nothing was echoed.
    Every other key and value the server writes stays in the text."""
    error = {k: v for k, v in body["error"].items() if k != "request_id"}
    return json.dumps({**body, "error": error}, ensure_ascii=False)


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            {"limit": "abc"},
            [{"field": "limit", "reason": "int_parsing"}],
        ),  # pydantic, before the tool
        ({"limit": 999}, [{"field": "limit", "reason": "out_of_range"}]),  # the tool's own bound
        ({"api_key": "sk_am_x"}, [{"field": "api_key", "reason": "unknown_argument"}]),
    ],
)
def test_validation_error_is_one_envelope_on_http_and_mcp(rpc_client, args, expected):
    r = rpc_client.post("/am/v1/tools/recall_memory", json=args, headers=VALID)
    assert r.status_code == 400 and r.json()["error"]["details"] == {"fields": expected}
    # The rejected value is never echoed: it is searched in every field of the body but
    # ``error.request_id``. That id is random, so it may hold the value's characters by chance.
    assert str(args[next(iter(args))]) not in _without_request_id(r.json())
    server = server_mod.build_server(repo=SimpleNamespace(), keyring=Keyring())
    request = CallToolRequest(
        method="tools/call", params=CallToolRequestParams(name="recall_memory", arguments=args)
    )
    with acting_as(Identity(tenant="u", user="u")):
        result = asyncio.run(server._mcp_server.request_handlers[CallToolRequest](request)).root
    assert result.structuredContent["error"]["details"] == {"fields": expected}


# --- CLI half (P4-8) --------------------------------------------------------


def _leaf_parsers(parser, path=()):
    """``{"noun verb": leaf parser}`` for every command of the ``am`` tree."""
    sub = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if sub is None:
        return {" ".join(path): parser}
    leaves = {}
    for word, child in sub.choices.items():
        leaves.update(_leaf_parsers(child, (*path, word)))
    return leaves


def _dests(parser):
    return {a.dest for a in parser._actions if not isinstance(a, argparse._HelpAction)}


def _am_lines(*roots):
    """Every ``am …`` command in fenced lines and inline code of the given docs."""
    for root in roots:
        # Dated runbooks and upgrade notes are migration records; they may name 0.2 spellings.
        paths = [root] if root.is_file() else sorted(root.rglob("*.md"))
        for path in [p for p in paths if not p.name.startswith(("20", "upgrading-to-"))]:
            text = path.read_text()
            spans = re.findall(r"`(am [^`\n]+)`", text)
            spans += [line.strip() for line in text.splitlines() if line.strip().startswith("am ")]
            for span in spans:
                span = (
                    re.sub(r"<[^>]+>", "1", span.split(" #")[0]).replace("[", "").replace("]", "")
                )
                yield path, span


def test_every_verb_has_a_cli_command_with_matching_flags():
    leaves = _leaf_parsers(build_parser())
    for v in VERBS:
        assert v.cli_path in leaves, v.id
        if v.mcp:
            assert _dests(leaves[v.cli_path]) - GLOBAL_DESTS == {
                a.name for a in arg_specs(v.mcp)
            } - {"workspace_id"}, v.id


def test_docs_am_lines_parse():
    for path, line in _am_lines(
        ROOT / "docs/usage", ROOT / "README.md", ROOT / "docs/README_zh.md"
    ):
        try:
            build_parser().parse_args(shlex.split(line)[1:])  # raises SystemExit on drift
        except SystemExit as exc:
            assert exc.code == 0, f"{path.name}: {line}"  # --help exits 0


# --- Generated docs (P7-2) --------------------------------------------------


def render_parity_matrix() -> str:
    """The per-tool parity table, one row per MCP verb in registry order."""
    rows = [
        "| Canonical id | MCP tool | Skill verb | CLI | HTTP | Destructive |",
        "|---|---|---|---|---|---|",
    ]
    for v in VERBS:
        if not v.mcp:
            continue
        http = f"`POST /am/v1/tools/{v.mcp}`" if v.http_rpc else "—"
        rows.append(
            f"| {v.id} | `{v.mcp}` | `{v.skill}` | `am {v.cli_path}` | {http} | "
            f"{'yes' if v.destructive else ''} |"
        )
    return "\n".join(rows)


def _write_block(text: str) -> None:
    """Rewrite only the text between the parity markers."""
    head, rest = PARITY_DOC.read_text().split("<!-- parity:begin -->")
    tail = rest.split("<!-- parity:end -->")[1]
    PARITY_DOC.write_text(f"{head}<!-- parity:begin -->\n{text}\n<!-- parity:end -->{tail}")


def test_tool_surface_parity_doc_matches_generated_matrix():
    doc = PARITY_DOC.read_text()
    block = doc.split("<!-- parity:begin -->")[1].split("<!-- parity:end -->")[0].strip()
    expected = render_parity_matrix()
    if os.environ.get("AM_WRITE_PARITY_DOC"):
        _write_block(expected)
        block = expected
    assert block == expected
    assert "| memory.recall | `recall_memory` | `recall-memory` | `am memory recall` |" in expected
    assert len(expected.splitlines()) == 2 + sum(1 for v in VERBS if v.mcp)
