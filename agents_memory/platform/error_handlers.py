"""One error envelope for the platform HTTP app (P4-2, interface contract section 7).

Every failure reaches the client as ``error_catalog.error_body``:
``{"error": {code, message, message_zh, request_id, details}}`` with the
catalog status. Route code raises :class:`MemoryError` codes or lets domain
exceptions propagate; :func:`add_error_handlers` maps them here, once.
"""

from __future__ import annotations

import logging
import uuid

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from agents_memory.auth import apikey
from agents_memory.memory import accounts, auth_links, keymint, mail, team_invites, teams
from agents_memory.memory.error_catalog import error_body, http_status, pick_lang
from agents_memory.memory.errors import REQUEST_ID, MemoryError, note_dead_store

logger = logging.getLogger(__name__)

# First isinstance match wins (LinkInvalid subclasses InvalidToken, so it comes first).
_DOMAIN_ERRORS = (
    (auth_links.LinkInvalid, "LINK_INVALID", None),
    (auth_links.RateLimited, "RATE_LIMITED", lambda e: {"retry_after": e.retry_after}),
    (accounts.InvalidCredentials, "INVALID_CREDENTIALS", None),
    (accounts.AccountDisabled, "ACCOUNT_DISABLED", None),
    (accounts.InvalidToken, "TOKEN_INVALID", None),
    (
        accounts.WeakPassword,
        "VALIDATION_ERROR",
        lambda e: {"fields": [{"field": "password", "reason": "length"}]},
    ),
    (mail.MailNotConfigured, "MAIL_NOT_CONFIGURED", None),
    (apikey.AuthError, "UNAUTHORIZED", lambda e: {"reason": e.reason}),
    (teams.TeamNotFoundError, "WORKSPACE_NOT_AVAILABLE", None),
    (teams.MembershipNotFoundError, "NOT_FOUND", lambda e: {"object": "member"}),
    (team_invites.InviteNotFoundError, "NOT_FOUND", lambda e: {"object": "invite"}),
    (teams.MembershipExistsError, "MEMBER_EXISTS", None),
    (team_invites.InviteExistsError, "INVITE_EXISTS", None),
    (teams.LastOwnerError, "LAST_OWNER", None),
    (teams.OwnerRequiredError, "OWNER_REQUIRED", None),
    (teams.UserNotFoundError, "USER_NOT_FOUND", None),
    (keymint.KeyLimitExceeded, "KEY_LIMIT_REACHED", None),
    # Only connectivity failures are retryable 503s; a DataError/IntegrityError is a bug (500).
    (
        (sa.exc.OperationalError, sa.exc.InterfaceError, sa.exc.TimeoutError),
        "STORE_UNAVAILABLE",
        None,
    ),
)


def _validation_fields(exc: RequestValidationError) -> list[dict]:
    """Field names, pydantic reasons and enum choices; input values are never echoed."""
    fields = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err.get("loc", ())[1:])
        item = {"field": field, "reason": err.get("type")}
        expected = (err.get("ctx") or {}).get("expected")
        if err.get("type") == "literal_error" and expected:
            item["allowed"] = expected
        fields.append(item)
    return fields


def classify(exc: Exception) -> tuple[str, dict | None]:
    """Map an exception to ``(catalog code, details)``."""
    if isinstance(exc, MemoryError):
        return exc.code.value, exc.detail.details
    if isinstance(exc, RequestValidationError):
        return "VALIDATION_ERROR", {"fields": _validation_fields(exc)}
    if isinstance(exc, StarletteHTTPException):
        if exc.status_code == 404:
            return "NOT_FOUND", {"object": "route"}
        if exc.status_code == 405:
            return "METHOD_NOT_ALLOWED", None
        if exc.status_code == 400:
            # FastAPI's own: it could not read or parse the body (e.g. JSON nested past its
            # limit). No route raises it; the caller's body is at fault, so it is not a 500.
            return "VALIDATION_ERROR", {"fields": [{"field": "body", "reason": "json_invalid"}]}
        return "INTERNAL_ERROR", None
    for cls, code, details in _DOMAIN_ERRORS:
        if isinstance(exc, cls):
            return code, details(exc) if details else None
    if isinstance(exc, RuntimeError) and "DSN" in str(exc):
        return "STORE_UNAVAILABLE", None
    return "INTERNAL_ERROR", None


def render_error(request: Request, code: str, details: dict | None = None) -> JSONResponse:
    """The catalog envelope in the caller's language, with the contract's headers.

    A ``STORE_UNAVAILABLE`` answer is rendered here, inside the app, and never reaches a route's
    breaker as an exception: it flags the request (:func:`note_dead_store`), which is what the
    breaker counts."""
    note_dead_store(request.state, code)
    lang = pick_lang(request.headers.get("accept-language"), request.cookies.get("am_ui_language"))
    request_id = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    body = error_body(code, lang, details, request_id)
    code = body["error"]["code"]
    headers = {"X-Request-ID": request_id}
    status = http_status(code)
    if code == "UNAUTHORIZED":
        headers["WWW-Authenticate"] = "Bearer"
    if status == 503:
        headers["Retry-After"] = "30"
    if code == "RATE_LIMITED" and (details or {}).get("retry_after"):
        headers["Retry-After"] = str(details["retry_after"])
    return JSONResponse(body, status_code=status, headers=headers)


async def _handle(request: Request, exc: Exception) -> JSONResponse:
    code, details = classify(exc)
    if code == "INTERNAL_ERROR" or code == "STORE_UNAVAILABLE":
        # The type only: exception text can carry SQL, DSNs or request values.
        logger.error(
            "request failed: %s %s -> %s (%s) request_id=%s",
            request.method,
            request.url.path,
            code,
            type(exc).__name__,
            getattr(request.state, "request_id", None),
        )
    return render_error(request, code, details)


def inbound_request_id(value: str | None) -> str:
    """The caller's ``X-Request-ID`` when it is a canonical UUID (the gateway sends its own, so one
    id names the request in both logs), else a fresh one; any other text never reaches a log line."""
    try:
        if value and str(uuid.UUID(value)) == value:
            return value
    except ValueError:
        pass
    return str(uuid.uuid4())


def add_error_handlers(app: FastAPI) -> None:
    """Register the one handler set and the request-id middleware on ``app``."""
    handled = {MemoryError, RequestValidationError, StarletteHTTPException, RuntimeError, Exception}
    handled.update(
        c for cls, _, _ in _DOMAIN_ERRORS for c in (cls if isinstance(cls, tuple) else (cls,))
    )
    for cls in handled:
        app.add_exception_handler(cls, _handle)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = inbound_request_id(request.headers.get("X-Request-ID"))
        token = REQUEST_ID.set(request.state.request_id)  # so log lines name the request they serve
        try:
            response = await call_next(request)
        finally:
            REQUEST_ID.reset(token)
        response.headers["X-Request-ID"] = request.state.request_id
        return response
