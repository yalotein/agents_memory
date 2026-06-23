"""FastAPI app factory for the orchestrator front door (auth/login seam).

This module assembles the *real* authenticated front door for the orchestrator:

* it wires whichever hardening middleware are present in this checkout
  (:func:`tracing.add_tracing`, :func:`error_handlers.add_error_handlers`,
  :func:`rate_limit.add_rate_limiting`), each guarded so a missing or awkward
  one never breaks startup;
* it mounts the auth routes built on the :mod:`auth` package: ``/login`` and
  ``/refresh`` broker Supabase GoTrue, ``/tenant`` resolves the caller's tenant,
  and ``/agent`` is the Bearer-verified entry point for the (absent) agent core.

Configuration is entirely environment-driven and read **at request time**, not
at import/construction time: ``create_app`` builds a fully functional app with
no environment set, and each route reads only ``SUPABASE_URL`` /
``SUPABASE_ANON_KEY`` when it actually runs — login/refresh broker to GoTrue and
token verification is remote (``/auth/v1/user``), so no ``JWT_SECRET`` or
service-role key is needed. No secrets are ever embedded here.

The LangGraph/RAG agent body is **not** present in this snapshot. ``/agent``
authenticates and tenant-scopes the request and then returns a structured,
honest "not wired" response via the :func:`_run_agent` hook — it never
fabricates agent intelligence. :func:`_run_agent` is the single, obvious
extension point where the orchestrator core plugs in.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .auth import gotrue, provisioning
from .auth.jwt_verify import AuthError, require_user

logger = logging.getLogger("langchain_agent.app")

SERVICE_NAME = "langchain-agent"


# --------------------------------------------------------------------------- #
# Request bodies                                                              #
# --------------------------------------------------------------------------- #


class LoginRequest(BaseModel):
    """Credentials for the password grant brokered to GoTrue."""

    email: str = Field(..., description="User email address.")
    password: str = Field(..., description="User password (forwarded to GoTrue only).")


class RefreshRequest(BaseModel):
    """A Supabase refresh token to exchange for a fresh session."""

    refresh_token: str = Field(..., description="Refresh token from a prior session.")


class AgentRequest(BaseModel):
    """A message for the (absent) agent core, with an optional session id."""

    message: str = Field(..., description="The user's message to the agent.")
    session_id: Optional[str] = Field(
        default=None, description="Opaque conversation/session id, if the client tracks one."
    )


# --------------------------------------------------------------------------- #
# Agent extension point                                                       #
# --------------------------------------------------------------------------- #


def _run_agent(claims: dict, tenant: dict, message: str, session_id: Optional[str]) -> dict:
    """Extension point where the LangGraph/RAG orchestrator core plugs in.

    In this partial snapshot the agent body (``ragflow/langchain_agent/``) is
    **absent**, so this function does the honest thing: it returns a structured
    response that proves the request was authenticated and tenant-scoped, and
    explicitly flags that no agent intelligence ran. It never fabricates a
    model answer.

    When the orchestrator lands, replace the body below with a call into the
    graph — e.g. ``graph.invoke({"messages": [...], "configurable": {...}})``
    keyed on ``tenant["tenant_id"]`` and ``session_id`` — and return its result.
    The auth/tenant contract (verified ``claims`` in, ``tenant`` resolved) stays
    exactly as it is here.
    """
    return {
        "tenant_id": tenant["tenant_id"],
        "sub": claims["sub"],
        "session_id": session_id,
        "status": "accepted",
        "note": "agent core not wired in this checkout",
        "echo": message,
    }


# --------------------------------------------------------------------------- #
# Hardening middleware wiring                                                  #
# --------------------------------------------------------------------------- #


def _wire_hardening(app: FastAPI) -> list[str]:
    """Wire whichever hardening middleware exist, returning the names wired.

    Each integration is guarded independently: a module that is missing, lacks
    its expected entrypoint, or raises while wiring is logged and skipped so the
    app always starts. The returned list is also stashed on
    ``app.state.wired_hardening`` for introspection/tests.
    """
    wired: list[str] = []

    # Tracing: per-request trace ids + structured trace logging. Safe at import.
    try:
        from . import tracing  # noqa: PLC0415

        if hasattr(tracing, "add_tracing"):
            tracing.add_tracing(app, service_name=SERVICE_NAME)
            wired.append("tracing")
    except Exception as exc:  # pragma: no cover - defensive; tracing is present
        logger.warning("tracing middleware not wired: %s", exc)

    # Rate limiting: token-bucket + sliding-window + per-IP, in-process only.
    try:
        from . import rate_limit  # noqa: PLC0415

        if hasattr(rate_limit, "add_rate_limiting"):
            rate_limit.add_rate_limiting(app)
            wired.append("rate_limit")
    except Exception as exc:  # pragma: no cover - defensive; rate_limit present
        logger.warning("rate-limit middleware not wired: %s", exc)

    # Error handlers: a catch-all Exception handler + request-id middleware.
    # NOTE: error_handlers._handle_known_exceptions lazily imports
    # `langchain_agent.supabase_memory` / `.ragflow_mcp`, which are ABSENT in
    # this snapshot. That import only fires when the *catch-all* runs, i.e. for
    # a genuinely unhandled exception. FastAPI routes HTTPException (our 401s)
    # through its own built-in handler, so the auth paths never hit the absent
    # imports. Wiring this is therefore safe at startup and for every auth
    # route; we still guard it so a future signature change can't break boot.
    try:
        from . import error_handlers  # noqa: PLC0415

        if hasattr(error_handlers, "add_error_handlers"):
            error_handlers.add_error_handlers(app)
            wired.append("error_handlers")
    except Exception as exc:  # pragma: no cover - defensive; module is present
        logger.warning("error handlers not wired: %s", exc)

    app.state.wired_hardening = wired
    logger.info("hardening middleware wired: %s", ", ".join(wired) or "(none)")
    return wired


# --------------------------------------------------------------------------- #
# App factory                                                                 #
# --------------------------------------------------------------------------- #


def create_app() -> FastAPI:
    """Build the orchestrator FastAPI app: hardening middleware + auth routes.

    Constructs a fully functional app with **no environment required**. All
    Supabase/JWT configuration is read lazily by the routes at request time, so
    importing this module and calling ``create_app()`` is always safe (used by
    the import smoke test and by ``python -m`` startup alike).
    """
    app = FastAPI(
        title="agents_memory orchestrator",
        description="Authenticated front door: Supabase-JWT auth seam over the orchestrator.",
        version="0.1.0",
    )

    _wire_hardening(app)

    @app.get("/health")
    def health() -> dict:
        """Liveness probe. Never touches auth or config."""
        return {"status": "ok", "service": SERVICE_NAME}

    @app.post("/login")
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

    @app.post("/refresh")
    def refresh(body: RefreshRequest):
        """Exchange a refresh token for a fresh Supabase session via GoTrue."""
        try:
            session = gotrue.refresh(body.refresh_token)
        except AuthError as exc:
            return _auth_error_response(exc)
        return _session_response(session)

    @app.get("/tenant")
    def tenant(claims: dict = Depends(require_user)) -> dict:
        """Resolve the verified caller to their tenant record.

        Requires a valid ``Authorization: Bearer <jwt>``; ``require_user`` raises
        a clean 401 otherwise. Returns ``{sub, tenant_id, email, provisioned}``.
        """
        return provisioning.tenant_for(claims)

    @app.post("/agent")
    def agent(body: AgentRequest, claims: dict = Depends(require_user)) -> dict:
        """Authenticated, tenant-scoped entry point for the agent core.

        Verifies the bearer token, resolves the tenant, then defers to
        :func:`_run_agent`. In this snapshot the agent body is absent, so the
        response is a structured "accepted / not wired" record — authenticated
        and tenant-scoped, but with no fabricated agent output.
        """
        tenant_record = provisioning.tenant_for(claims)
        return _run_agent(claims, tenant_record, body.message, body.session_id)

    return app


# --------------------------------------------------------------------------- #
# Response helpers                                                            #
# --------------------------------------------------------------------------- #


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
