"""Auth routes moved from :mod:`app`: ``/login``, ``/refresh``, ``/tenant``, ``/magic-link``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .auth import gotrue, provisioning
from .auth.jwt_verify import AuthError


class LoginRequest(BaseModel):
    """Credentials for the password grant brokered to GoTrue."""

    email: str = Field(..., description="User email address.")
    password: str = Field(..., description="User password (forwarded to GoTrue only).")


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

    @router.post("/login")
    def login(body: LoginRequest):
        """Broker an email/password login to Supabase GoTrue.

        Returns a normalised session ``{access_token, refresh_token,
        token_type, expires_in, user}``. On an upstream auth failure the
        :class:`AuthError` status (401 for bad creds, 5xx preserved) is rendered
        as a clean JSON error rather than leaking a stack trace.
        """
        try:
            session = gotrue.password_login(body.email, body.password)
        except AuthError as exc:
            return _auth_error_response(exc)
        return _session_response(session)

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
            "email": None,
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
    """Project a GoTrue session onto the fields our clients consume.

    GoTrue returns a rich object; we surface the stable subset and default
    ``token_type`` to ``bearer`` when the upstream omits it.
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
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"message": exc.detail, "status": exc.status_code}},
    )
