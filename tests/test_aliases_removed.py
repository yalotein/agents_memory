"""0.3.0 removed the 0.2 aliases (D-10, P13-1): root HTTP routes, gateway POSTs, legacy fields,
legacy error codes and the alias warnings are gone; only the canonical surface answers."""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent import app as app_module
from extensions.custom_services.langchain_agent.app import create_app
from extensions.memory import error_catalog

OLD_ROUTES = [  # contract section 8 HTTP rows plus the root A2A and memory-tool routes
    ("POST", "/login"), ("POST", "/refresh"), ("POST", "/magic-link"), ("POST", "/auth/password"),
    ("GET", "/tenant"), ("POST", "/provision-key"), ("GET", "/keys"), ("DELETE", "/keys/k1"),
    ("GET", "/teams"), ("POST", "/teams"), ("GET", "/teams/team_x/members"), ("POST", "/teams/team_x/members"),
    ("POST", "/teams/team_x/invites"), ("POST", "/invites/inv_1/accept"), ("POST", "/invites/inv_1/decline"),
    ("POST", "/teams/team_x/members/u1/role"), ("DELETE", "/teams/team_x/members/u1"),
    ("GET", "/teams/team_x/retention"), ("POST", "/teams/team_x/retention"),
    ("POST", "/teams/team_x/retention/enforce"), ("GET", "/prompt-templates"), ("POST", "/prompt-templates"),
    ("POST", "/agent"), ("GET", "/a2a/peers"), ("GET", "/a2a/peers/p1/skills"), ("POST", "/a2a/call"),
    ("GET", "/memory/tools"), ("POST", "/memory/tools/list_workspaces"),
]
LEGACY_FIELDS = {"tenant", "tenant_id", "team", "sub", "invitee_sub", "display_name", "response",
                 "recorded_memory_id"}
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
    r = TestClient(platform_app).request(method, path, json={}, headers={"Authorization": "Bearer sk_am_bogus"})
    assert r.status_code == 404 and "deprecation" not in r.headers and "link" not in r.headers


def _paths(app) -> set[str]:
    """Every APIRoute path, including those inside included routers (FastAPI keeps them nested)."""
    paths = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            paths.add(route.path)
        elif hasattr(route, "effective_route_contexts"):
            paths |= {c.path for c in route.effective_route_contexts() if isinstance(c.original_route, APIRoute)}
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
        r = gateway.client.post(path, json={"language": "en"}, headers={"Origin": "http://testserver"})
        assert r.status_code == 404 and "set-cookie" not in r.headers, path
        assert "deprecation" not in r.headers
    assert not gateway.client.cookies.get("am_workspace_session")


def test_session_get_has_no_directory(entered):
    assert set(entered.client.get("/workbench/session").json()) == SESSION_KEYS


def test_legacy_codes_and_alias_warnings_gone():
    assert not hasattr(error_catalog, "LEGACY_CODE")
    assert "legacy_code" not in error_catalog.error_body("STORE_UNAVAILABLE")["error"]["details"]
    assert {"DEPRECATED_NAME", "IGNORED_ARGUMENT"}.isdisjoint(error_catalog.WARNINGS)
