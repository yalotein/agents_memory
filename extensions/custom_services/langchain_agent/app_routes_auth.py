"""Auth routes: ``/login`` and ``/auth/password`` (native accounts, 0014),
``/tenant``, and ``/refresh`` + ``/magic-link`` (still GoTrue until P3-11/P5-2)."""

from __future__ import annotations

import logging

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from extensions.memory import accounts

from .auth import gotrue, live_principal, provisioning, throttle
from .auth.jwt_verify import AuthError

logger = logging.getLogger("langchain_agent.auth_routes")

# 10 failed logins per normalized email per 15 minutes; then 429 even with the right password.
LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S = 10, 900


class LoginRequest(BaseModel):
    """Credentials for a native account (verified against the scrypt hash in Postgres)."""

    email: str = Field(..., max_length=320, description="User email address.")
    password: str = Field(..., max_length=accounts.PASSWORD_MAX, description="User password.")


class SetPasswordRequest(BaseModel):
    """A one-time invite or reset token plus the new password."""

    token: str = Field(..., max_length=128, description="The token from the set-password link.")
    password: str = Field(..., max_length=1024, description="New password (12-256 characters).")


class RefreshRequest(BaseModel):
    """A Supabase refresh token to exchange for a fresh session."""

    refresh_token: str = Field(..., description="Refresh token from a prior session.")


class MagicLinkRequest(BaseModel):
    """Email address to send a Supabase magic-link/OTP to."""

    email: str = Field(..., description="User email address.")


def create_router(*, personal_identity) -> APIRouter:
    """Build the auth router; ``personal_identity`` is ``live_principal.require_personal_identity``."""
    require_personal_identity = personal_identity
    router = APIRouter()
    failures = throttle.KeyedWindow(LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW_S)

    @router.post("/login")
    def login(body: LoginRequest):
        """Native email/password login: opens an 8-hour ``ams_`` session.

        Keeps the 0.1.x session shape ``{access_token, refresh_token (null),
        token_type, expires_in, user}``. Unknown email, pending account and
        wrong password are one 401; a disabled account is 403 (only after the
        password verified); 10 failures per email in 15 minutes is 429.
        """
        try:
            key = accounts.normalize_email(body.email)
        except ValueError:
            key = body.email.strip().casefold()
        wait = failures.blocked(key)
        if wait is not None:
            return _error(429, "too many failed logins; try again later", {"Retry-After": str(wait)})
        try:
            with live_principal.engine().begin() as conn:
                session = accounts.login(conn, body.email, body.password)
        except accounts.InvalidCredentials:
            failures.record_failure(key)
            return _error(401, "invalid email or password")
        except accounts.AccountDisabled:
            return _error(403, "account disabled")
        except (RuntimeError, sa.exc.SQLAlchemyError) as exc:
            logger.error("login: memory store unavailable: %s", type(exc).__name__)
            return _error(500, "memory store unavailable")
        return _session_response(session)

    @router.post("/auth/password", status_code=204)
    def set_password(body: SetPasswordRequest):
        """Redeem a one-time invite or reset link: set the password, activate the account."""
        try:
            with live_principal.engine().begin() as conn:
                accounts.set_password_with_token(conn, body.token, body.password)
        except accounts.WeakPassword as exc:
            return _error(400, str(exc))
        except (accounts.InvalidToken, accounts.AccountNotFound):
            return _error(400, "invalid or expired link")
        except (RuntimeError, sa.exc.SQLAlchemyError) as exc:
            logger.error("set-password: memory store unavailable: %s", type(exc).__name__)
            return _error(500, "memory store unavailable")
        return Response(status_code=204)

    @router.post("/refresh")
    def refresh(body: RefreshRequest):
        """Exchange a refresh token for a fresh Supabase session via GoTrue."""
        try:
            session = gotrue.refresh(body.refresh_token)
        except AuthError as exc:
            return _auth_error_response(exc)
        return _session_response(session)

    @router.get("/tenant")
    def tenant(auth=Depends(require_personal_identity)) -> dict:
        """Resolve the verified caller to their tenant record.

        Accepts EITHER auth plane (``Depends(require_personal_identity)``): a Supabase
        user JWT (remote-GoTrue verified) or an ``sk_am_`` API key (Postgres
        verified). Both resolve to the same ``tenant_id == sub`` contract; a
        key-authenticated caller reports ``provisioned: true`` (the presented
        key IS the provisioned credential) and ``email: None``.
        """
        principal, claims = auth
        if principal.auth_method == "jwt":
            return provisioning.tenant_for(claims)
        return {
            "sub": principal.tenant_id,
            "tenant_id": principal.tenant_id,
            "email": claims.get("email"),
            "provisioned": True,
        }

    @router.post("/magic-link")
    def magic_link(body: MagicLinkRequest):
        """Broker a magic-link/OTP request to Supabase GoTrue.

        The orchestrator owns the anon key, so the client never sends email
        credentials directly to Supabase. Returns a lightweight acknowledgement.
        """
        try:
            gotrue.magic_link(body.email)
        except AuthError as exc:
            return _auth_error_response(exc)
        return {"sent": True}

    return router


def _session_response(session: dict) -> dict:
    """Project a session (native or GoTrue) onto the fields our clients consume.

    Native sessions have no refresh token, so ``refresh_token`` is null; a
    GoTrue session may omit ``token_type``, which defaults to ``bearer``.
    """
    return {
        "access_token": session.get("access_token"),
        "refresh_token": session.get("refresh_token"),
        "token_type": session.get("token_type", "bearer"),
        "expires_in": session.get("expires_in"),
        "user": session.get("user"),
    }


def _auth_error_response(exc: AuthError) -> JSONResponse:
    """Render an :class:`AuthError` as a clean JSON error at its status code."""
    return _error(exc.status_code, exc.detail)


def _error(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"message": message, "status": status}}, headers=headers)
