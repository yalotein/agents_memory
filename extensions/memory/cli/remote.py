"""API mode for ``am``: the control plane over ``/am/v1`` and the data plane over ``/am/v1/tools``.

``http_client`` is the test seam (tests return ``TestClient(create_app())``).
The bearer is ``--api-key-stdin`` (or the hidden argv ``--api-key``), then
``AGENTS_MEMORY_API_KEY``, then the saved login credentials. A request without
a credential is still sent, so the platform answers its own 401.
The legacy login helpers (``_http_*``, saved credentials) serve ``auth login``
and ``auth logout`` until P4-9 moves them to ``/am/v1/auth/session``.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from extensions.auth.apikey import AuthError

from ..error_catalog import error_body
from ..errors import MemoryError, MemoryErrorCode
from ..server import API_KEY_ENV
from .printers import CliError, Ctx

ORCHESTRATOR_URL_ENV = "AGENTS_MEMORY_ORCHESTRATOR_URL"
ORCHESTRATOR_URL_DEFAULT = "http://127.0.0.1:8009"
CREDENTIALS_PATH_ENV = "AGENTS_MEMORY_CREDENTIALS"
_STATUS_CODES = {401: "UNAUTHORIZED", 403: "OWNER_REQUIRED", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
                 409: "CONFLICT", 413: "PAYLOAD_TOO_LARGE", 429: "RATE_LIMITED"}


def http_client() -> httpx.Client:
    """The HTTP client every platform call uses (replaced in tests)."""
    return httpx.Client(timeout=30.0)


def _target(ctx: Ctx) -> tuple[str, str | None]:
    """``(base URL, bearer)`` from the flags, the environment and the saved login."""
    path = _credentials_path()
    saved = json.loads(path.read_text()) if path.is_file() else {}
    base = (saved.get("orchestrator_url") or _orchestrator_url()).rstrip("/")
    token = ctx.api_key or os.environ.get(API_KEY_ENV) or saved.get("api_key") or saved.get("access_token")
    return base, token


def call_api(method: str, path: str, ctx: Ctx, json: dict | None = None) -> dict:
    """One ``/am/v1`` request; an error status raises :class:`CliError` with the catalog envelope."""
    base, token = _target(ctx)
    headers = {"Accept-Language": "en" if ctx.json else ctx.lang}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = http_client().request(method, f"{base}/am/v1{path}", json=json, headers=headers)
    except httpx.TransportError as exc:
        raise CliError(error_body("STORE_UNAVAILABLE", details={"reason": "platform_unreachable",
                                                                "url": base})) from exc
    try:
        body = resp.json() if resp.content else {}
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        if not (isinstance(body, dict) and isinstance(body.get("error"), dict) and body["error"].get("code")):
            fallback = "STORE_UNAVAILABLE" if resp.status_code >= 500 else "VALIDATION_ERROR"
            body = error_body(_STATUS_CODES.get(resp.status_code, fallback), details={"status": resp.status_code})
        raise CliError(body)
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
    kept = {k: str(v).lower() if isinstance(v, bool) else v for k, v in params.items() if v not in (None, False)}
    return f"?{urlencode(kept)}" if kept else ""


# verb id -> (method, path, body) from the parsed args and the context.
ROUTES: dict[str, Any] = {
    "auth.whoami": lambda a, c: ("GET", "/me", None),
    "keys.list": lambda a, c: ("GET", "/keys" + _query(include_revoked=a.include_revoked, limit=a.limit,
                                                       cursor=a.cursor), None),
    "keys.create": lambda a, c: ("POST", "/keys", {"label": a.label, "host": a.host,
                                                    "workspace_id": None if c.workspace in (None, "personal") else c.workspace}),
    "keys.rotate": lambda a, c: ("POST", f"/keys/{_seg(a.key_id)}/rotate", None),
    "teams.create": lambda a, c: ("POST", "/teams", {"name": a.name}),
    "teams.list": lambda a, c: ("GET", "/teams", None),
    "teams.show": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}", None),
    "teams.delete": lambda a, c: ("DELETE", f"/teams/{_seg(a.team_id)}", {"confirm_name": a.team_id}),
    "members.leave": lambda a, c: ("DELETE", f"/teams/{_seg(a.team_id)}/members/me", None),
    "teams.transfer": lambda a, c: ("POST", f"/teams/{_seg(a.team_id)}/transfer", {"user_id": a.user_id}),
    "members.list": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}/members", None),
    "members.add": lambda a, c: ("POST", f"/teams/{_seg(a.team_id)}/members", _account(a.user, a.role)),
    "members.update_role": lambda a, c: ("PATCH", f"/teams/{_seg(a.team_id)}/members/{_seg(a.user_id)}",
                                         {"role": a.role}),
    "members.remove": lambda a, c: ("DELETE", f"/teams/{_seg(a.team_id)}/members/{_seg(a.user_id)}", None),
    "invites.create": lambda a, c: ("POST", f"/teams/{_seg(a.team_id)}/invites", _account(a.user_id, a.role)),
    "invites.list": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}/invites" if a.team_id else "/invites", None),
    "invites.revoke": lambda a, c: ("DELETE", f"/teams/{_seg(a.team_id)}/invites/{_seg(a.invite_id)}", None),
    "invites.accept": lambda a, c: ("POST", f"/invites/{_seg(a.invite_id)}/accept", None),
    "invites.decline": lambda a, c: ("POST", f"/invites/{_seg(a.invite_id)}/decline", None),
    "retention.show": lambda a, c: ("GET", f"/teams/{_seg(a.team_id)}/retention", None),
    "retention.set": lambda a, c: ("PUT", f"/teams/{_seg(a.team_id)}/retention",
                                   {"retention_days": a.days, "document_retention_days": a.document_days}),
    "retention.run": lambda a, c: ("POST", f"/teams/{_seg(a.team_id)}/retention/runs",
                                   {"dry_run": a.dry_run, "confirm_team_id": None if a.dry_run else a.team_id}),
}


def control(verb_id: str, args: Any, ctx: Ctx) -> dict:
    """Run one control-plane command over ``/am/v1``."""
    if verb_id == "keys.revoke":
        ids = args.key_id or [k["key_id"] for k in call_api("GET", "/keys?limit=200", ctx).get("keys", [])
                              if k.get("status") == "active"]
        for key_id in ids:
            call_api("DELETE", f"/keys/{_seg(key_id)}", ctx)
        return {"revoked": ids}
    if verb_id == "workspaces.use":
        spaces = call_tool("list_workspaces", {}, ctx).get("workspaces", [])
        match = next((w for w in spaces if w.get("workspace_id") == args.workspace_id), None)
        if match is None:
            raise CliError(error_body("WORKSPACE_NOT_AVAILABLE"))
        return {"workspace_id": match["workspace_id"], "name": match.get("name"), "role": match.get("role"),
                "use": f"--workspace {match['workspace_id']} (or AM_WORKSPACE)"}
    method, path, body = ROUTES[verb_id](args, ctx)
    return call_api(method, path, ctx, body)


# --------------------------------------------------------------------------- #
# Legacy login plane (root aliases), kept for ``auth login`` / ``auth logout``  #
# --------------------------------------------------------------------------- #


def _orchestrator_url() -> str:
    return os.environ.get(ORCHESTRATOR_URL_ENV, ORCHESTRATOR_URL_DEFAULT).rstrip("/")


def _credentials_path() -> Path:
    override = os.environ.get(CREDENTIALS_PATH_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "agents_memory" / "credentials.json"


def _http_post(url: str, body: dict, *, bearer: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return _raise_or_json(httpx.post(url, json=body, headers=headers, timeout=15.0))


def _http_delete(url: str, *, bearer: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
    return _raise_or_json(httpx.delete(url, headers=headers, timeout=15.0))


def _raise_or_json(resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        detail = _extract_error(resp)
        if resp.status_code in (401, 403):
            raise AuthError(detail, reason="unknown")
        raise MemoryError(
            message=detail,
            code=MemoryErrorCode.STORE_UNAVAILABLE if resp.status_code >= 500 else MemoryErrorCode.VALIDATION_ERROR,
        )
    if not resp.content:
        return {}
    return resp.json()


def _extract_error(resp: httpx.Response) -> str:
    try:
        data: Any = resp.json()
    except Exception:
        return f"http {resp.status_code}"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("detail")
            if msg:
                return str(msg)
        detail = data.get("detail")
        if detail:
            return str(detail)
    return f"http {resp.status_code}"


def _save_credentials(creds: dict) -> Path:
    path = _credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: stage to a sibling .tmp, fsync, then os.replace(); a crash
    # mid-write leaves the previous file intact, never a half-written blob.
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(creds, indent=2, sort_keys=True))
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass  # best-effort on filesystems without fsync; the rename is still atomic
    os.replace(tmp, path)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def _load_credentials() -> dict:
    path = _credentials_path()
    if not path.is_file():
        raise MemoryError(message="no saved credentials — run `am auth login` first",
                          code=MemoryErrorCode.UNAUTHORIZED)
    return json.loads(path.read_text())
