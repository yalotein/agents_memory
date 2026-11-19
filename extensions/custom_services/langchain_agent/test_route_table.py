"""The platform app's HTTP surface is exactly the documented route table."""

from __future__ import annotations

from pathlib import Path

from fastapi.routing import APIRoute

from extensions.custom_services.langchain_agent import app as app_module
from extensions.custom_services.langchain_agent.app import create_app

EXPECTED_ROUTES = sorted(
    [
        ("POST", "/login"),
        ("POST", "/refresh"),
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
        ("GET", "/teams/{tenant}/members"),  # web_admin duplicate
        ("POST", "/teams/{tenant}/members"),
        ("POST", "/teams/{tenant}/invites"),
        ("POST", "/invites/{invite_id}/accept"),
        ("POST", "/invites/{invite_id}/decline"),
        ("POST", "/teams/{tenant}/members/{sub}/role"),
        ("DELETE", "/teams/{tenant}/members/{sub}"),
        ("GET", "/teams/{tenant}/retention"),
        ("PUT", "/teams/{tenant}/retention"),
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
        ("GET", "/workbench/{asset}"),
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
