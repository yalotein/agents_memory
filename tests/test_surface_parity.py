"""HTTP RPC and CLI surface parity with the verb registry (no database needed)."""

import argparse
import os
import re
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from extensions.auth.apikey import AuthError, Identity
from extensions.custom_services.langchain_agent.error_handlers import add_error_handlers
from extensions.memory import server as server_mod
from extensions.memory.cli.tree import GLOBAL_DESTS, build_parser
from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.keyring import Keyring
from extensions.memory.verbs import TOOL_ORDER, VERBS, arg_specs
from extensions.memory.web_api import create_tools_router

ROOT = Path(__file__).parents[1]
PARITY_DOC = ROOT / "docs/architecture/tool-surface-parity.md"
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
    # Authenticated, so the handler's route check runs; a known tool may still fail on its arguments.
    for mcp in TOOL_ORDER:
        r = rpc_client.post(f"/am/v1/tools/{mcp}", json={}, headers=VALID)
        assert (r.json().get("error") or {}).get("code") != "UNKNOWN_TOOL", mcp
    r = rpc_client.post("/am/v1/tools/nope", json={}, headers=VALID)
    assert r.status_code == 404 and r.json()["error"]["code"] == "UNKNOWN_TOOL"


def test_workbench_is_absent_by_design():
    js = "".join(p.read_text() for p in (ROOT / "extensions/memory/web").rglob("*.js"))
    assert "renderOperation" not in js and "const groups" not in js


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
                span = re.sub(r"<[^>]+>", "1", span.split(" #")[0]).replace("[", "").replace("]", "")
                yield path, span


def test_every_verb_has_a_cli_command_with_matching_flags():
    leaves = _leaf_parsers(build_parser())
    for v in VERBS:
        assert v.cli_path in leaves, v.id
        if v.mcp:
            assert _dests(leaves[v.cli_path]) - GLOBAL_DESTS == {a.name for a in arg_specs(v.mcp)} - {"workspace_id"}, v.id


def test_docs_am_lines_parse():
    for path, line in _am_lines(ROOT / "docs/usage", ROOT / "README.md", ROOT / "README_zh.md"):
        try:
            build_parser().parse_args(shlex.split(line)[1:])   # raises SystemExit on drift
        except SystemExit as exc:
            assert exc.code == 0, f"{path.name}: {line}"   # --help exits 0


# --- Generated docs (P7-2) --------------------------------------------------

def render_parity_matrix() -> str:
    """The per-tool parity table, one row per MCP verb in registry order."""
    rows = ["| Canonical id | MCP tool | Skill verb | CLI | HTTP | Destructive |",
            "|---|---|---|---|---|---|"]
    for v in VERBS:
        if not v.mcp:
            continue
        http = f"`POST /am/v1/tools/{v.mcp}`" if v.http_rpc else "—"
        rows.append(f"| {v.id} | `{v.mcp}` | `{v.skill}` | `am {v.cli_path}` | {http} | "
                    f"{'yes' if v.destructive else ''} |")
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
