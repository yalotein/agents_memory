"""API mode for ``am``: the control plane over ``/am/v1`` and the data plane over ``/am/v1/tools``.

``http_client`` is the test seam (tests return ``TestClient(create_app())``).
The base URL is the profile's and the bearer is the credential
:func:`.auth.resolve_credential` picked (``Ctx.url``, ``Ctx.api_key``). A
request without a credential is still sent, so the platform answers its own 401.
"""

from __future__ import annotations

import os
import sys
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from ..error_catalog import error_body
from .messages import t
from .printers import CliError, Ctx

ORCHESTRATOR_URL_ENV = "AGENTS_MEMORY_ORCHESTRATOR_URL"
ORCHESTRATOR_URL_DEFAULT = "http://127.0.0.1:8009"
CREDENTIALS_PATH_ENV = "AGENTS_MEMORY_CREDENTIALS"
_STATUS_CODES = {
    401: "UNAUTHORIZED",
    403: "OWNER_REQUIRED",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    429: "RATE_LIMITED",
}


def http_client() -> httpx.Client:
    """The HTTP client every platform call uses (replaced in tests)."""
    return httpx.Client(timeout=30.0)


def _orchestrator_url() -> str:
    return os.environ.get(ORCHESTRATOR_URL_ENV, ORCHESTRATOR_URL_DEFAULT).rstrip("/")


def platform_url(ctx: Ctx) -> str:
    """The platform base URL every ``/am/v1`` call goes to."""
    return (ctx.url or _orchestrator_url()).rstrip("/")


def call_api(
    method: str, path: str, ctx: Ctx, json: dict | None = None, *, bearer: str | None = None
) -> dict:
    """One ``/am/v1`` request; an error status raises :class:`CliError` with the catalog envelope."""
    base, token = platform_url(ctx), bearer or ctx.api_key
    headers = {"Accept-Language": "en" if ctx.json else ctx.lang}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = http_client().request(method, f"{base}/am/v1{path}", json=json, headers=headers)
    except httpx.TransportError as exc:
        raise CliError(
            error_body("STORE_UNAVAILABLE", details={"reason": "platform_unreachable", "url": base})
        ) from exc
    try:
        body = resp.json() if resp.content else {}
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        if not (
            isinstance(body, dict)
            and isinstance(body.get("error"), dict)
            and body["error"].get("code")
        ):
            fallback = "STORE_UNAVAILABLE" if resp.status_code >= 500 else "VALIDATION_ERROR"
            body = error_body(
                _STATUS_CODES.get(resp.status_code, fallback), details={"status": resp.status_code}
            )
        raise CliError(body)
    if ctx.verbose and resp.headers.get("X-Request-ID"):  # an error prints its id with the envelope
        print(
            f"{t('label.request_id', 'zh' if ctx.lang == 'zh' else 'en')}{resp.headers['X-Request-ID']}",
            file=sys.stderr,
        )
    return body or {"ok": True}


def call_tool(mcp: str, arguments: dict, ctx: Ctx) -> dict:
    """Run one MCP tool through ``POST /am/v1/tools/{mcp}``."""
    result = call_api("POST", f"/tools/{mcp}", ctx, arguments)
    if isinstance(result.get("error"), dict):
        raise CliError(result)
    return result


def _seg(value: str) -> str:
    return quote(str(value), safe="")


def _account(user: str, role: str | None) -> dict:
    """``members add`` and ``invites create`` take an email or an account id."""
    return {"email" if "@" in user else "user_id": user, "role": role or "member"}


def _query(**params: Any) -> str:
    kept = {
        k: str(v).lower() if isinstance(v, bool) else v
        for k, v in params.items()
        if v not in (None, False)
    }
    return f"?{urlencode(kept)}" if kept else ""


def _ds(c: Ctx, dataset_id: str | None = None) -> str:
    path = f"/workspaces/{_seg(c.workspace or 'personal')}/datasets"
    return f"{path}/{_seg(dataset_id)}" if dataset_id else path


# verb id -> (method, path, body) from the parsed args and the context.
ROUTES: dict[str, Any] = {
    "auth.whoami": lambda a, c: ("GET", "/me", None),
    "auth.language_set": lambda a, c: ("PATCH", "/me", {"language": a.language}),
    "keys.list": lambda a, c: (
        "GET",
        "/keys" + _query(include_revoked=a.include_revoked, limit=a.limit, cursor=a.cursor),
        None,
    ),
    "keys.create": lambda a, c: (
        "POST",
        "/keys",
        {
            "label": a.label,
            "host": a.host,
            "expires_days": a.expires_days,
            "workspace_id": None if c.workspace in (None, "personal") else c.workspace,
        },
    ),
    "keys.rotate": lambda a, c: ("POST", f"/keys/{_seg(a.key_id)}/rotate", None),
    "datasets.list": lambda a, c: ("GET", _ds(c), None),
    "datasets.create": lambda a, c: ("POST", _ds(c), {"name": a.name}),
    "datasets.update": lambda a, c: ("PATCH", _ds(c, a.dataset_id), {"name": a.name}),
    "datasets.delete": lambda a, c: (
        "DELETE",
        _ds(c, a.dataset_id),
        {"confirm_name": a.confirm_name},
    ),
    "teams.create": lambda a, c: ("POST", "/teams", {"name": a.name}),
    "teams.list": lambda a, c: ("GET", "/teams", None),
    "teams.show": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}", None),
    "teams.delete": lambda a, c: (
        "DELETE",
        f"/teams/{_seg(a.team_id)}",
        {"confirm_name": a.team_id},
    ),
    "members.leave": lambda a, c: ("DELETE", f"/teams/{_seg(a.team_id)}/members/me", None),
    "teams.transfer": lambda a, c: (
        "POST",
        f"/teams/{_seg(a.team_id)}/transfer",
        {"user_id": a.user_id},
    ),
    "members.list": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}/members", None),
    "members.add": lambda a, c: (
        "POST",
        f"/teams/{_seg(a.team_id)}/members",
        _account(a.user, a.role),
    ),
    "members.update_role": lambda a, c: (
        "PATCH",
        f"/teams/{_seg(a.team_id)}/members/{_seg(a.user_id)}",
        {"role": a.role},
    ),
    "members.remove": lambda a, c: (
        "DELETE",
        f"/teams/{_seg(a.team_id)}/members/{_seg(a.user_id)}",
        None,
    ),
    "invites.create": lambda a, c: (
        "POST",
        f"/teams/{_seg(a.team_id)}/invites",
        _account(a.user_id, a.role),
    ),
    "invites.list": lambda a, c: (
        "GET",
        f"/teams/{_seg(a.team_id)}/invites" if a.team_id else "/invites",
        None,
    ),
    "invites.revoke": lambda a, c: (
        "DELETE",
        f"/teams/{_seg(a.team_id)}/invites/{_seg(a.invite_id)}",
        None,
    ),
    "invites.accept": lambda a, c: ("POST", f"/invites/{_seg(a.invite_id)}/accept", None),
    "invites.decline": lambda a, c: ("POST", f"/invites/{_seg(a.invite_id)}/decline", None),
    "retention.show": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}/retention", None),
    "retention.set": lambda a, c: (
        "PUT",
        f"/teams/{_seg(a.team_id)}/retention",
        {"retention_days": a.days, "document_retention_days": a.document_days},
    ),
    "retention.run": lambda a, c: (
        "POST",
        f"/teams/{_seg(a.team_id)}/retention/runs",
        {"dry_run": a.dry_run, "confirm_team_id": None if a.dry_run else a.team_id},
    ),
}


def control(verb_id: str, args: Any, ctx: Ctx) -> dict:
    """Run one control-plane command over ``/am/v1``."""
    if verb_id == "keys.revoke":
        ids = args.key_id or [
            k["key_id"]
            for k in call_api("GET", "/keys?limit=200", ctx).get("keys", [])
            if k.get("status") == "active"
        ]
        for key_id in ids:
            call_api("DELETE", f"/keys/{_seg(key_id)}", ctx)
        return {"revoked": ids}
    if verb_id == "workspaces.use":
        spaces = call_tool("list_workspaces", {}, ctx).get("workspaces", [])
        match = next((w for w in spaces if w.get("workspace_id") == args.workspace_id), None)
        if match is None:
            raise CliError(error_body("WORKSPACE_NOT_AVAILABLE"))
        return {
            "workspace_id": match["workspace_id"],
            "name": match.get("name"),
            "role": match.get("role"),
        }
    method, path, body = ROUTES[verb_id](args, ctx)
    return call_api(method, path, ctx, body)
