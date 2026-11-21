"""Identity routes under ``/am/v1`` (native accounts, 0014): session, password, links, ``me``.

The root ``/login``, ``/auth/password``, ``/magic-link`` and ``/tenant`` are aliases in
:mod:`.app_aliases`. Root ``/refresh`` (GoTrue) stays unaliased here until P5-2 deletes it.
"""

from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from extensions.memory import accounts, auth_links, mail
from extensions.memory.error_catalog import pick_lang
from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from . import rate_limit
from .auth import gotrue, live_principal, throttle

# 10 failed logins per normalized email per 15 minutes; then 429 even with the right password.
LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S = 10, 900
NONE: dict = {"x-am-credentials": []}
PERSONAL: dict = {"x-am-credentials": ["personal"]}
BOTH: dict = {"x-am-credentials": ["personal", "pinned"]}


class LoginRequest(BaseModel):
    """Credentials for a native account (verified against the scrypt hash in Postgres)."""

    email: str = Field(..., max_length=320, description="User email address.")
    password: str = Field(..., max_length=accounts.PASSWORD_MAX, description="User password.")


class SetPasswordRequest(BaseModel):
    """A one-time invite or reset token plus the new password."""

    token: str = Field(..., max_length=128, description="The token from the set-password link.")
    password: str = Field(..., max_length=1024, description="New password (12-256 characters).")


class EmailRequest(BaseModel):
    """The email address a one-time link is mailed to."""

    email: str = Field(..., max_length=320, description="User email address.")


class TokenRequest(BaseModel):
    """A one-time link token."""

    token: str = Field(..., max_length=128, description="The token from the emailed link.")


class RefreshRequest(BaseModel):
    """A Supabase refresh token to exchange for a fresh session."""

    refresh_token: str = Field(..., description="Refresh token from a prior session.")


def session_body(session: dict) -> dict:
    """The v1 session shape: ``{access_token, token_type, expires_at, user_id, email}``."""
    return {k: session[k] for k in ("access_token", "token_type", "expires_at", "user_id", "email")}


def _open_session(conn, user_id: str) -> dict:
    """A session for a link's user; a non-active account makes the link invalid."""
    acct = accounts.lookup(conn, [user_id]).get(user_id)
    if acct is None or acct["status"] != "active":
        raise auth_links.LinkInvalid()
    token, expires_at = accounts.open_session(conn, user_id)
    return {"access_token": token, "token_type": "bearer", "expires_at": expires_at.isoformat(),
            "user_id": user_id, "email": acct["email"]}


def _mail_ip(request: Request) -> str | None:
    """The caller IP for the per-IP mail limit; None when the peer is not an IP address."""
    ip = rate_limit.client_ip(request)
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None


def _request_link(request: Request, email: str, purpose: str) -> Response:
    # Checked before any connection or lookup: an unconfigured host says so for every email.
    if not mail.mail_configured():
        raise mail.MailNotConfigured("mail is not configured")
    try:
        accounts.normalize_email(email)
    except ValueError as exc:
        raise invalid_field("email", "invalid") from exc
    lang = pick_lang(request.headers.get("accept-language"), request.cookies.get("am_ui_language"))
    with live_principal.engine().connect() as conn:
        auth_links.request_link(conn, email=email, purpose=purpose, ip=_mail_ip(request), lang=lang)
    return Response(content="{}", status_code=202, media_type="application/json")


def create_router(*, personal_identity) -> APIRouter:
    """Build the ``/am/v1`` identity router; ``personal_identity`` is ``require_personal_identity``."""
    router = APIRouter()
    failures = throttle.KeyedWindow(LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S)

    @router.post("/auth/session", openapi_extra=NONE)
    def create_session(body: LoginRequest) -> dict:
        """Native email/password sign-in: opens an 8-hour ``ams_`` session (no refresh token).

        Unknown email, pending account and wrong password are one 401; a disabled
        account is 403 (only after the password verified); 10 failures per email in
        15 minutes is 429.
        """
        try:
            key = accounts.normalize_email(body.email)
        except ValueError:
            key = body.email.strip().casefold()
        wait = failures.blocked(key)
        if wait is not None:
            raise MemoryError(code=MemoryErrorCode.RATE_LIMITED, details={"retry_after": wait})
        # InvalidCredentials, AccountDisabled and a dead store render through the error handlers.
        try:
            with live_principal.engine().begin() as conn:
                session = accounts.login(conn, body.email, body.password)
        except accounts.InvalidCredentials:
            failures.record_failure(key)
            raise
        return session_body(session)

    @router.delete("/auth/session", status_code=204, openapi_extra=PERSONAL)
    def delete_session(
        auth=Depends(personal_identity),
        authorization: str | None = Header(None, alias="Authorization"),
    ):
        """Sign out: revoke the presented ``ams_`` session token."""
        credential = (authorization or "").partition(" ")[2].strip()
        if not credential.startswith(accounts.SESSION_PREFIX):
            raise invalid_field("authorization", "not_a_session")
        with live_principal.engine().begin() as conn:
            accounts.revoke_session(conn, credential)
        return Response(status_code=204)

    @router.post("/auth/password", status_code=204, openapi_extra=NONE)
    def set_password(body: SetPasswordRequest):
        """Redeem a one-time invite or reset link: set the password, activate the account."""
        try:
            with live_principal.engine().begin() as conn:
                accounts.set_password_with_token(conn, body.token, body.password)
        except accounts.AccountNotFound as exc:
            raise MemoryError(code=MemoryErrorCode.TOKEN_INVALID) from exc
        return Response(status_code=204)

    @router.post("/auth/magic-link", status_code=202, openapi_extra=NONE)
    def magic_link(body: EmailRequest, request: Request):
        """Mail a sign-in link; 202 for any email (the link goes only to an active account)."""
        return _request_link(request, body.email, "magic")

    @router.post("/auth/magic-link/redeem", openapi_extra=NONE)
    def redeem_magic_link(body: TokenRequest) -> dict:
        """Exchange a one-time sign-in link for a session (the same body as sign-in)."""
        with live_principal.engine().begin() as conn:
            user_id = auth_links.consume_token(conn, token=body.token, purposes=("magic",))["user_id"]
            return _open_session(conn, user_id)

    @router.post("/auth/password-reset", status_code=202, openapi_extra=NONE)
    def password_reset(body: EmailRequest, request: Request):
        """Mail a password-reset link; 202 for any email."""
        return _request_link(request, body.email, "reset")

    @router.post("/auth/password-reset/confirm", openapi_extra=NONE)
    def confirm_password_reset(body: SetPasswordRequest) -> dict:
        """Consume a reset or invite link, set the password (activating a pending account), sign in.

        A weak password rolls the transaction back, so the link stays usable.
        """
        with live_principal.engine().begin() as conn:
            user_id = auth_links.consume_token(conn, token=body.token, purposes=("reset", "invite"))["user_id"]
            try:
                accounts.set_password(conn, user_id, body.password)
            except accounts.AccountNotFound as exc:  # disabled since the link was sent
                raise auth_links.LinkInvalid() from exc
            return _open_session(conn, user_id)

    @router.get("/me", openapi_extra=BOTH)
    def me(auth=Depends(live_principal.require_live_principal)) -> dict:
        """Who the presented credential is: user, sign-in method and key kind."""
        principal, claims = auth
        kind = live_principal.key_kind(auth)
        email = claims.get("email")
        if email is None and kind is not None:
            with live_principal.engine().connect() as conn:
                email = accounts.lookup(conn, [principal.user_id]).get(principal.user_id, {}).get("email")
        method = {"api_key": "key"}.get(principal.auth_method, principal.auth_method)
        return {
            "user_id": principal.user_id,
            "email": email,
            "auth_method": method,
            "key_kind": kind,
            "pinned_workspace_id": principal.tenant_id if kind == "pinned" else None,
        }

    return router


def create_refresh_router() -> APIRouter:
    """Root ``/refresh`` (GoTrue): kept as is, without an alias, until P5-2 deletes it."""
    router = APIRouter()

    @router.post("/refresh")
    def refresh(body: RefreshRequest):
        """Exchange a refresh token for a fresh Supabase session via GoTrue."""
        session = gotrue.refresh(body.refresh_token)
        return {
            "access_token": session.get("access_token"),
            "refresh_token": session.get("refresh_token"),
            "token_type": session.get("token_type", "bearer"),
            "expires_in": session.get("expires_in"),
            "user": session.get("user"),
        }

    return router
