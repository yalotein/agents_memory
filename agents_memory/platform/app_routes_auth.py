"""Identity routes under ``/am/v1`` (native accounts, 0014): session, password, links, ``me``.

Sessions have no refresh: sign in again after 8 hours.
"""

from __future__ import annotations

import ipaddress
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from agents_memory.memory import accounts, auth_links, mail, rls
from agents_memory.memory.error_catalog import pick_lang
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from . import rate_limit
from .auth import live_principal, throttle

# 10 failed logins per normalized email and client IP per 15 minutes, and 100 per email from any
# address (MSEC-10: a stranger cannot lock an account out from one address); then 429.
LOGIN_FAILURE_LIMIT, LOGIN_EMAIL_LIMIT, LOGIN_FAILURE_WINDOW_S = 10, 100, 900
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


class LanguageRequest(BaseModel):
    """The language mail uses for this person first (design 40 section 7)."""

    language: Literal["en", "zh"] = Field(..., description="en or zh.")


class TokenRequest(BaseModel):
    """A one-time link token."""

    token: str = Field(..., max_length=128, description="The token from the emailed link.")


def session_body(session: dict) -> dict:
    """The v1 session shape: ``{access_token, token_type, expires_at, user_id, email}``."""
    return {k: session[k] for k in ("access_token", "token_type", "expires_at", "user_id", "email")}


def _open_session(conn, user_id: str) -> dict:
    """A session for a link's user; a non-active account makes the link invalid."""
    acct = accounts.lookup(conn, [user_id]).get(user_id)
    if acct is None or acct["status"] != "active":
        raise auth_links.LinkInvalid()
    token, expires_at = accounts.open_session(conn, user_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires_at.isoformat(),
        "user_id": user_id,
        "email": acct["email"],
    }


def _mail_ip(request: Request) -> str | None:
    """The caller IP for the per-IP mail limit; None when the peer is not an IP address."""
    ip = rate_limit.client_ip(request)
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None


class LoginThrottle:
    """Wrong-password counters shared by sign-in and key re-auth, so neither adds guesses to the other."""

    def __init__(self) -> None:
        self.pair = throttle.KeyedWindow(LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S)
        self.email = throttle.KeyedWindow(LOGIN_EMAIL_LIMIT, LOGIN_FAILURE_WINDOW_S)

    def check(self, email: str, request: Request) -> None:
        """RATE_LIMITED while the email and client IP, or the email alone, is over its limit."""
        wait = self.pair.blocked(f"{email}\0{rate_limit.client_ip(request)}") or self.email.blocked(
            email
        )
        if wait is not None:
            raise MemoryError(code=MemoryErrorCode.RATE_LIMITED, details={"retry_after": wait})

    def record(self, email: str, request: Request) -> None:
        self.pair.record_failure(f"{email}\0{rate_limit.client_ip(request)}")
        self.email.record_failure(email)


def _no_context():
    """Sign-in, session and link routes touch only the RLS-exempt account tables."""
    return rls.connect(live_principal.engine(), tenant=None, user=None)


def _request_link(
    request: Request, email: str, purpose: str, background: BackgroundTasks
) -> Response:
    # Checked before any connection or lookup: an unconfigured host says so for every email.
    if not mail.mail_configured():
        raise mail.MailNotConfigured("mail is not configured")
    try:
        accounts.normalize_email(email)
    except ValueError as exc:
        raise invalid_field("email", "invalid") from exc
    # The request language, else both; a saved account language beats either (prepare_link).
    lang = pick_lang(
        request.headers.get("accept-language"), request.cookies.get("am_ui_language"), "both"
    )
    with _no_context() as conn:  # prepare_link commits itself
        send = auth_links.prepare_link(
            conn, email=email, purpose=purpose, ip=_mail_ip(request), lang=lang
        )
    if send is not None:
        # Sent after the answer, off the request: a provider round trip inside the request made
        # the answer late for an active account only, which told who has one.
        background.add_task(send)
    return Response(content="{}", status_code=202, media_type="application/json")


def create_router(*, personal_identity, failures: LoginThrottle) -> APIRouter:
    """Build the ``/am/v1`` identity router; ``personal_identity`` is ``require_personal_identity``."""
    router = APIRouter()

    @router.post("/auth/session", openapi_extra=NONE)
    def create_session(body: LoginRequest, request: Request) -> dict:
        """Native email/password sign-in: opens an 8-hour ``ams_`` session (no refresh token).

        Unknown email, pending account and wrong password are one 401; a disabled
        account is 403 (only after the password verified); 10 failures per email and
        client IP, or 100 per email, in 15 minutes is 429.
        """
        try:
            email = accounts.normalize_email(body.email)
        except ValueError:
            email = body.email.strip().casefold()
        failures.check(email, request)
        # InvalidCredentials, AccountDisabled and a dead store render through the error handlers.
        try:
            with _no_context() as conn:
                session = accounts.login(conn, body.email, body.password)
                conn.commit()
        except accounts.InvalidCredentials:
            failures.record(email, request)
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
        with _no_context() as conn:
            accounts.revoke_session(conn, credential)
            conn.commit()
        return Response(status_code=204)

    @router.post("/auth/password", status_code=204, openapi_extra=NONE)
    def set_password(body: SetPasswordRequest):
        """Redeem a one-time invite or reset link: set the password, activate the account; a reset revokes keys."""
        try:
            with _no_context() as conn:
                accounts.set_password_with_token(conn, body.token, body.password)
                conn.commit()
        except accounts.AccountNotFound as exc:
            raise MemoryError(code=MemoryErrorCode.TOKEN_INVALID) from exc
        return Response(status_code=204)

    @router.post("/auth/magic-link", status_code=202, openapi_extra=NONE)
    def magic_link(body: EmailRequest, request: Request, background: BackgroundTasks):
        """Mail a sign-in link; 202 for any email (the link goes only to an active account).

        The answer never waits for the mail provider: the mail is sent after it."""
        return _request_link(request, body.email, "magic", background)

    @router.post("/auth/magic-link/redeem", openapi_extra=NONE)
    def redeem_magic_link(body: TokenRequest) -> dict:
        """Exchange a one-time sign-in link for a session (the same body as sign-in)."""
        with _no_context() as conn:
            user_id = auth_links.consume_token(conn, token=body.token, purposes=("magic",))[
                "user_id"
            ]
            session = _open_session(conn, user_id)
            conn.commit()
        return session

    @router.post("/auth/password-reset", status_code=202, openapi_extra=NONE)
    def password_reset(body: EmailRequest, request: Request, background: BackgroundTasks):
        """Mail a password-reset link; 202 for any email, sent without waiting for the provider."""
        return _request_link(request, body.email, "reset", background)

    @router.post("/auth/password-reset/confirm", openapi_extra=NONE)
    def confirm_password_reset(body: SetPasswordRequest) -> dict:
        """Consume a reset or invite link, set the password (activating a pending account), sign in.

        A reset link also revokes every active key of the user.

        A weak password rolls the transaction back, so the link stays usable.
        """
        with _no_context() as conn:
            link = auth_links.consume_token(conn, token=body.token, purposes=("reset", "invite"))
            user_id = link["user_id"]
            try:  # a reset also revokes the user's keys (MSEC-07)
                accounts.set_password(
                    conn, user_id, body.password, revoke_keys=link["purpose"] == "reset"
                )
            except accounts.AccountNotFound as exc:  # disabled since the link was sent
                raise auth_links.LinkInvalid() from exc
            session = _open_session(conn, user_id)
            conn.commit()
        return session

    @router.get("/me", openapi_extra=BOTH)
    def me(auth=Depends(live_principal.require_live_principal)) -> dict:
        """Who the presented credential is: user, sign-in method, key kind and saved language."""
        principal, claims = auth
        kind = live_principal.key_kind(auth)
        acct = claims  # a session's claims carry email and language; a key's come from its account
        if kind is not None:
            with _no_context() as conn:
                acct = accounts.lookup(conn, [principal.user_id]).get(principal.user_id, {})
        method = {"api_key": "key"}.get(principal.auth_method, principal.auth_method)
        return {
            "user_id": principal.user_id,
            "email": acct.get("email"),
            "auth_method": method,
            "key_kind": kind,
            "pinned_workspace_id": principal.tenant_id if kind == "pinned" else None,
            "language": acct.get("language"),
        }

    @router.patch("/me", openapi_extra=PERSONAL)
    def set_language(body: LanguageRequest, auth=Depends(personal_identity)) -> dict:
        """Save the person's language (``en`` or ``zh``); invite, reset and sign-in mail use it first."""
        principal, _claims = auth
        with _no_context() as conn:
            try:
                accounts.set_language(conn, principal.user_id, body.language)
            except accounts.AccountNotFound as exc:
                raise MemoryError(
                    code=MemoryErrorCode.NOT_FOUND, details={"object": "account"}
                ) from exc
            conn.commit()
        return {"user_id": principal.user_id, "language": body.language}

    return router
