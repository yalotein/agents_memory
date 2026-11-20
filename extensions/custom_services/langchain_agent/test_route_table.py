"""The platform app's HTTP surface is exactly the documented route table."""

from __future__ import annotations

from pathlib import Path

from fastapi.routing import APIRoute

from extensions.custom_services.langchain_agent import app as app_module
from extensions.custom_services.langchain_agent.app import create_app
from extensions.custom_services.langchain_agent.auth.live_principal import require_live_principal

from .test_live_principal import REMOVED_MEMBER_ROUTES

EXPECTED_ROUTES = sorted(
    [
        ("POST", "/login"),
        ("POST", "/auth/password"),
        ("GET", "/tenant"),
        ("POST", "/magic-link"),
        ("POST", "/agent"),
        ("GET", "/prompt-templates"),
        ("POST", "/prompt-templates"),
        ("PUT", "/prompt-templates/{template_id}"),
        ("DELETE", "/prompt-templates/{template_id}"),
        ("POST", "/provision-key"),
        ("GET", "/keys"),
        ("DELETE", "/keys/{key_id}"),
        ("POST", "/teams"),
        ("GET", "/teams"),
        ("GET", "/teams/{tenant}/members"),
        ("POST", "/teams/{tenant}/members"),
        ("POST", "/teams/{tenant}/invites"),
        ("POST", "/invites/{invite_id}/accept"),
        ("POST", "/invites/{invite_id}/decline"),
        ("POST", "/teams/{tenant}/members/{sub}/role"),
        ("DELETE", "/teams/{tenant}/members/{sub}"),
        ("GET", "/teams/{tenant}/retention"),
        ("POST", "/teams/{tenant}/retention"),
        ("POST", "/teams/{tenant}/retention/enforce"),
        ("GET", "/a2a/peers"),
        ("GET", "/a2a/peers/{peer_id}/skills"),
        ("POST", "/a2a/call"),
        ("GET", "/health"),
        ("GET", "/ready"),
        ("GET", "/memory/tools"),
        ("POST", "/memory/tools/{name}"),
        ("GET", "/workbench"),
        ("HEAD", "/workbench"),
        ("GET", "/workbench/{asset:path}"),
        ("HEAD", "/workbench/{asset:path}"),
        ("POST", "/am/v1/auth/session"),
        ("DELETE", "/am/v1/auth/session"),
        ("POST", "/am/v1/auth/password"),
        ("POST", "/am/v1/auth/magic-link"),
        ("POST", "/am/v1/auth/magic-link/redeem"),
        ("POST", "/am/v1/auth/password-reset"),
        ("POST", "/am/v1/auth/password-reset/confirm"),
        ("GET", "/am/v1/me"),
        ("GET", "/am/v1/keys"),
        ("POST", "/am/v1/keys"),
        ("DELETE", "/am/v1/keys/{key_id}"),
        ("POST", "/am/v1/keys/{key_id}/rotate"),
        ("GET", "/am/v1/workspaces"),
        ("GET", "/am/v1/tools"),
        ("POST", "/am/v1/tools/{mcp}"),
        ("POST", "/am/v1/teams"),
        ("GET", "/am/v1/teams"),
        ("GET", "/am/v1/teams/{team_id}"),
        ("DELETE", "/am/v1/teams/{team_id}"),
        ("GET", "/am/v1/teams/{team_id}/members"),
        ("POST", "/am/v1/teams/{team_id}/members"),
        ("DELETE", "/am/v1/teams/{team_id}/members/me"),
        ("PATCH", "/am/v1/teams/{team_id}/members/{user_id}"),
        ("DELETE", "/am/v1/teams/{team_id}/members/{user_id}"),
        ("POST", "/am/v1/teams/{team_id}/transfer"),
        ("POST", "/am/v1/teams/{team_id}/invites"),
        ("GET", "/am/v1/teams/{team_id}/invites"),
        ("GET", "/am/v1/invites"),
        ("DELETE", "/am/v1/teams/{team_id}/invites/{invite_id}"),
        ("POST", "/am/v1/invites/{invite_id}/accept"),
        ("POST", "/am/v1/invites/{invite_id}/decline"),
        ("GET", "/am/v1/teams/{team_id}/retention"),
        ("PUT", "/am/v1/teams/{team_id}/retention"),
        ("POST", "/am/v1/teams/{team_id}/retention/runs"),
        ("GET", "/am/v1/workspaces/{workspace_id}/datasets"),
        ("POST", "/am/v1/workspaces/{workspace_id}/datasets"),
        ("PATCH", "/am/v1/workspaces/{workspace_id}/datasets/{dataset_id}"),
        ("DELETE", "/am/v1/workspaces/{workspace_id}/datasets/{dataset_id}"),
        ("POST", "/am/v1/agent/messages"),
        ("GET", "/am/v1/a2a/peers"),
        ("GET", "/am/v1/a2a/peers/{peer_id}/skills"),
        ("POST", "/am/v1/a2a/peers/{peer_id}/calls"),
    ]
)


def _routes(app) -> list[tuple[str, str]]:
    """(method, path) per APIRoute, excluding /_internal/* (openapi/docs are not APIRoutes).

    FastAPI 0.165 keeps included routers as ``_IncludedRouter`` entries, so
    those are flattened through their effective route contexts.
    """
    pairs = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            pairs.extend((m, route.path) for m in route.methods)
        elif hasattr(route, "effective_route_contexts"):
            pairs.extend(
                (m, ctx.path)
                for ctx in route.effective_route_contexts()
                if isinstance(ctx.original_route, APIRoute)
                for m in ctx.methods
            )
    return sorted(p for p in pairs if not p[1].startswith("/_internal/"))


def test_route_table_is_exactly_the_documented_surface():
    assert _routes(create_app()) == EXPECTED_ROUTES


def test_app_module_is_under_500_lines():
    assert len(Path(app_module.__file__).read_text().splitlines()) <= 500


EXEMPT = {
    "/health", "/ready", "/login", "/auth/password", "/magic-link",
    "/workbench", "/workbench/{asset:path}", "/am/v1/auth/password", "/am/v1/auth/magic-link",
    "/am/v1/auth/magic-link/redeem", "/am/v1/auth/password-reset", "/am/v1/auth/password-reset/confirm",
}
# Signing in is unauthenticated; signing out (DELETE on the same path) is not.
EXEMPT_ROUTES = {("POST", "/am/v1/auth/session")}


def _exempt(method: str, path: str) -> bool:
    return path in EXEMPT or (method, path) in EXEMPT_ROUTES


def _api_routes(app) -> list:
    routes = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            routes.append(route)
        elif hasattr(route, "effective_route_contexts"):
            # The effective context carries the mounted path (e.g. under /am/v1) and dependant.
            routes.extend(
                ctx
                for ctx in route.effective_route_contexts()
                if isinstance(ctx.original_route, APIRoute)
            )
    return [r for r in routes if not r.path.startswith("/_internal/")]


def _dependency_calls(dependant) -> set:
    calls = {dependant.call}
    for sub in dependant.dependencies:
        calls |= _dependency_calls(sub)
    return calls


def _normalize(path: str) -> str:
    """Map a concrete test path onto its route template."""
    for route in _api_routes(create_app()):
        if route.path_regex.match(path.format(team="team_x")):
            return route.path
    return path


def _live_routes(app) -> set[tuple[str, str]]:
    return {(m, p) for m, p in _routes(app) if not _exempt(m, p)}


def test_every_authenticated_route_depends_on_require_live_principal():
    for route in _api_routes(create_app()):
        for method in route.methods:
            if not _exempt(method, route.path):
                assert require_live_principal in _dependency_calls(route.dependant), (method, route.path)


def test_removed_member_table_covers_every_live_route():
    assert {(m, _normalize(p)) for m, p, _ in REMOVED_MEMBER_ROUTES} == _live_routes(create_app())


def test_each_method_path_registered_once():
    routes = _routes(create_app())
    assert len(routes) == len(set(routes)) and ("PUT", "/teams/{tenant}/retention") not in routes
