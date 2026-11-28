"""0.3.0 removed the 0.2 aliases (D-10): root HTTP routes, gateway POSTs, legacy fields, legacy error
codes and alias warnings (P13-1); old CLI and Skill spellings and the registry aliases (P13-2)."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from test_surface_parity import render_parity_matrix

from agents_memory.memory import cli, error_catalog
from agents_memory.memory.cli import auth as cli_auth
from agents_memory.memory.cli import remote
from agents_memory.memory.errors import MemoryError
from agents_memory.memory.verbs import Verb
from agents_memory.platform import app as app_module
from agents_memory.platform.app import create_app

SKILL_DIR = Path(__file__).parents[1] / "agents_memory/claude-code-skills/agents-memory"
SKILL_MD = SKILL_DIR / "SKILL.md"
_spec = importlib.util.spec_from_file_location(
    "memory_skill_client_p13", SKILL_DIR / "memory_client.py"
)
memory_client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(memory_client)

OLD_ROUTES = [  # contract section 8 HTTP rows plus the root A2A and memory-tool routes
    ("POST", "/login"),
    ("POST", "/refresh"),
    ("POST", "/magic-link"),
    ("POST", "/auth/password"),
    ("GET", "/tenant"),
    ("POST", "/provision-key"),
    ("GET", "/keys"),
    ("DELETE", "/keys/k1"),
    ("GET", "/teams"),
    ("POST", "/teams"),
    ("GET", "/teams/team_x/members"),
    ("POST", "/teams/team_x/members"),
    ("POST", "/teams/team_x/invites"),
    ("POST", "/invites/inv_1/accept"),
    ("POST", "/invites/inv_1/decline"),
    ("POST", "/teams/team_x/members/u1/role"),
    ("DELETE", "/teams/team_x/members/u1"),
    ("GET", "/teams/team_x/retention"),
    ("POST", "/teams/team_x/retention"),
    ("POST", "/teams/team_x/retention/enforce"),
    ("GET", "/prompt-templates"),
    ("POST", "/prompt-templates"),
    ("POST", "/agent"),
    ("GET", "/a2a/peers"),
    ("GET", "/a2a/peers/p1/skills"),
    ("POST", "/a2a/call"),
    ("GET", "/memory/tools"),
    ("POST", "/memory/tools/list_workspaces"),
]
LEGACY_FIELDS = {
    "tenant",
    "tenant_id",
    "team",
    "sub",
    "invitee_sub",
    "display_name",
    "response",
    "recorded_memory_id",
}
SESSION_KEYS = {"workspace_id", "workspace_name", "dataset_id", "expires_at", "language"}


@pytest.fixture
def platform_app(monkeypatch):
    monkeypatch.delattr(app_module._db_engine, "_engine", raising=False)
    monkeypatch.delattr(app_module._memory_repo, "_repo", raising=False)
    application = create_app()
    with TestClient(application):
        yield application


@pytest.mark.parametrize("method,path", OLD_ROUTES, ids=lambda x: str(x))
def test_old_root_route_is_gone(platform_app, method, path):
    # A bogus bearer: an alias route would answer 401 (or 422) before any store access; a missing one is 404.
    r = TestClient(platform_app).request(
        method, path, json={}, headers={"Authorization": "Bearer sk_am_bogus"}
    )
    assert r.status_code == 404 and "deprecation" not in r.headers and "link" not in r.headers


def _paths(app) -> set[str]:
    """Every APIRoute path, including those inside included routers (FastAPI keeps them nested)."""
    paths = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            paths.add(route.path)
        elif hasattr(route, "effective_route_contexts"):
            paths |= {
                c.path
                for c in route.effective_route_contexts()
                if isinstance(c.original_route, APIRoute)
            }
    return paths


def test_only_v1_health_and_workbench_routes_remain(platform_app):
    paths = _paths(platform_app)
    assert "/am/v1/me" in paths  # the walk sees included routers
    # /_internal/* are the operator stats routes of the hardening layer, not aliases.
    rest = {p for p in paths if not p.startswith(("/am/v1/", "/_internal/"))}
    assert rest <= {"/health", "/ready", "/workbench", "/workbench/{asset:path}"}


def _property_names(node) -> set[str]:
    names: set[str] = set()
    if isinstance(node, dict):
        names |= set(node.get("properties", {}))
        for value in node.values():
            names |= _property_names(value)
    elif isinstance(node, list):
        for value in node:
            names |= _property_names(value)
    return names


def test_openapi_has_no_legacy_field(platform_app):
    spec = platform_app.openapi()
    assert not LEGACY_FIELDS & _property_names(spec.get("components", {}).get("schemas", {}))


def test_workbench_post_aliases_are_gone(gateway):
    for path in ("/workbench/session", "/workbench/language"):
        r = gateway.client.post(
            path, json={"language": "en"}, headers={"Origin": "http://testserver"}
        )
        assert r.status_code == 404 and "set-cookie" not in r.headers, path
        assert "deprecation" not in r.headers
    assert not gateway.client.cookies.get("am_workspace_session")


def test_session_get_has_no_directory(entered):
    assert set(entered.client.get("/workbench/session").json()) == SESSION_KEYS


def test_legacy_codes_and_alias_warnings_gone():
    assert not hasattr(error_catalog, "LEGACY_CODE")
    assert "legacy_code" not in error_catalog.error_body("STORE_UNAVAILABLE")["error"]["details"]
    assert {"DEPRECATED_NAME", "IGNORED_ARGUMENT"}.isdisjoint(error_catalog.WARNINGS)


# --- CLI, Skill and registry (P13-2) ---------------------------------------------------------------


@pytest.fixture
def no_http(tmp_path, monkeypatch):
    """No network, no DB and no user profile: an old spelling must fail in argparse, before any call."""
    for name in (
        "AGENTS_MEMORY_API_KEY",
        "AGENTS_MEMORY_KEY_ALIAS",
        "AGENTS_MEMORY_KEYRING",
        "AGENTS_MEMORY_TEAM_KEYRING",
        "AGENTS_MEMORY_DSN",
        "AM_PROFILE",
        "AM_WORKSPACE",
        "AGENTS_MEMORY_WORKSPACE_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))

    def refuse(request):
        raise httpx.ConnectError("no network in this test", request=request)

    monkeypatch.setattr(
        remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(refuse))
    )
    monkeypatch.setattr(
        memory_client, "call_tool", lambda *a, **k: pytest.fail("Skill reached the server")
    )


def _rc(fn, argv):
    try:
        return fn(argv)
    except SystemExit as e:
        return e.code


def _ring(tmp_path, keys: dict) -> Path:
    path = tmp_path / "ring.json"
    path.write_text(json.dumps(keys))
    return path


def cli_auth_args(argv: list[str]) -> Namespace:
    return cli.build_parser().parse_args([*argv, "auth", "whoami"])


OLD_ARGV = [
    ["start", "--title", "t"],
    ["recall", "inv_1"],
    ["ruled-out", "inv_1"],
    ["redact-quote"],
    ["remember", "note"],
    ["forget", "m1"],
    ["login"],
    ["logout"],
    ["keys", "mint"],
    ["teams", "add-member", "team_x", "u1"],
    ["teams", "remove-member", "team_x", "u1"],
    ["teams", "members", "team_x"],
    ["teams", "retention", "enforce", "team_x"],
    ["memory", "recall", "--thread", "t1"],
    ["investigations", "list", "--team", "team_x"],
    ["keys", "list", "--local"],
    ["keys", "create", "--identity", "alice"],
    ["findings", "add", "inv_1", "--created-by", "alice"],
    ["keys", "list", "--api-key", "sk_am_x"],
]


@pytest.mark.parametrize("argv", OLD_ARGV, ids=" ".join)
def test_old_cli_spelling_exits_2(argv, capsys, no_http):
    assert _rc(cli.main, argv) == 2 and "deprecated" not in capsys.readouterr().err


def test_bare_investigations_prints_help(capsys, no_http):
    assert _rc(cli.main, ["investigations"]) == 0 and capsys.readouterr().out.startswith(
        "usage: am investigations"
    )


def test_bare_module_prints_help():
    p = subprocess.run(
        [sys.executable, "-m", "agents_memory.memory"],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=Path(__file__).parents[1],
        check=False,
    )
    assert p.returncode == 0 and p.stdout.startswith("usage: am")


def test_team_keyring_env_is_not_read(tmp_path, no_http):
    ring = _ring(tmp_path, {"team_x": "sk_am_t"})
    env = {"AGENTS_MEMORY_TEAM_KEYRING": str(ring), "AGENTS_MEMORY_KEY_ALIAS": "team_x"}
    # The old ring path is ignored, so the alias alone has no ring: keyring_unset, never the team key.
    with pytest.raises(MemoryError) as exc:
        cli_auth.resolve_credential(cli_auth_args([]), env, cli_auth.load_profile("default"))
    assert exc.value.detail.details["fields"][0]["reason"] == "keyring_unset"


@pytest.mark.parametrize(
    "argv",
    [
        ["recall-memories"],
        ["corpus-upload", "f.txt"],
        ["search-corpus", "--query", "q"],
        ["annotation-list"],
        ["prompts-list"],
        ["ruled-out", "inv_1"],
        ["list-workspaces", "--api-key", "sk_am_x"],
        ["list-ruled-out", "--investigation-id", "i1", "--dataset-id", "ds_x"],
    ],
    ids=" ".join,
)
def test_old_skill_spelling_exits_2(argv, no_http):
    assert _rc(memory_client.main, argv) == 2


def test_skill_dataset_selector_parses():
    ns = memory_client.build_parser().parse_args(
        ["search-documents", "--query", "q", "--dataset-id", "ds_1"]
    )
    assert ns.dataset_id == "ds_1"


def test_registry_and_docs_have_no_aliases():
    assert "aliases" not in {f.name for f in dataclasses.fields(Verb)}
    assert "Deprecated names" not in render_parity_matrix()
    assert not re.search(
        r"\b(recall-memories|corpus-upload|search-corpus|annotation-create|prompts-list|list_my_teams)\b",
        SKILL_MD.read_text(),
    )
