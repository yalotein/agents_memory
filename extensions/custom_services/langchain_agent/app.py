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

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from extensions.auth import principal as auth_principal
from extensions.memory import keymint
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

from .auth import gotrue, provisioning
from .auth.jwt_verify import AuthError, require_user

logger = logging.getLogger("langchain_agent.app")

SERVICE_NAME = "langchain-agent"


def _db_engine() -> sa.Engine:
    """Lazy singleton SQLAlchemy engine for the memory store (``AGENTS_MEMORY_DSN``).

    Created on first call and cached on the function object. Routes are
    import-safe because the DSN is only read when a DB-backed endpoint runs.
    """
    engine = getattr(_db_engine, "_engine", None)
    if engine is None:
        url = resolve_dsn(APP_DSN_ENV)
        engine = sa.create_engine(
            url,
            future=True,
            pool_pre_ping=True,
            # Bound connections: recycle after 30 min to dodge silent TCP drops
            # behind load balancers / NAT / reverse proxies.
            pool_recycle=1800,
            connect_args={
                "options": "-csearch_path=agents_memory",
                "connect_timeout": 5,
            },
        )
        _db_engine._engine = engine  # type: ignore[attr-defined]
    return engine  # type: ignore[return-value]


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


class MagicLinkRequest(BaseModel):
    """Email address to send a Supabase magic-link/OTP to."""

    email: str = Field(..., description="User email address.")


class ProvisionKeyRequest(BaseModel):
    """Optional metadata when provisioning a new ``sk_am_`` API key."""

    label: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Human-readable label for the key (e.g. 'claude-code').",
    )
    host: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Host name/identifier where the key will be used.",
    )


# --------------------------------------------------------------------------- #
# Agent extension point                                                       #
# --------------------------------------------------------------------------- #


def _run_agent(
    claims: dict,
    tenant: dict,
    message: str,
    session_id: Optional[str],
    principal: "auth_principal.Principal",
) -> dict:
    """Extension point where the LangGraph/RAG orchestrator core plugs in.

    In this partial snapshot the agent body (``ragflow/langchain_agent/``) is
    **absent**, so this function does the honest thing: it returns a structured
    response that proves the request was authenticated and tenant-scoped, and
    explicitly flags that no agent intelligence ran. It never fabricates a
    model answer.

    ``principal`` is the M4 canonical identity (``principal_id == sub``): the
    orchestrator core consumes it — and the ``session_id`` (canonical
    ``thread_id`` alias) — to key memory recall/write via the repo ``Scope``
    seam. When the orchestrator lands, replace the body below with a call into
    the graph — e.g. ``graph.invoke({"messages": [...], "configurable":
    {...}})`` keyed on ``principal.tenant_id`` and ``session_id`` — and return
    its result. The auth/tenant contract (verified ``claims`` in, ``tenant``
    resolved, canonical ``principal``) stays exactly as it is here.
    """
    return {
        "tenant_id": tenant["tenant_id"],
        "sub": claims["sub"],
        "principal_id": principal.principal_id,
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
        principal = auth_principal.principal_from_claims(claims)
        return _run_agent(claims, tenant_record, body.message, body.session_id, principal)

    @app.post("/magic-link")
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

    @app.post("/provision-key")
    def provision_key(body: ProvisionKeyRequest, claims: dict = Depends(require_user)) -> dict:
        """Mint a fresh ``sk_am_`` API key scoped to the authenticated user.

        Gated by a valid Supabase user token; the plaintext key is returned
        exactly once. The key resolves to ``Identity(tenant=sub, user=sub)`` so
        the same Supabase account sees one shared memory namespace everywhere.
        """
        sub = claims["sub"]
        try:
            with _db_engine().connect() as conn:
                plaintext, key_id = keymint.mint_key(
                    conn,
                    sub=sub,
                    tenant=sub,
                    user=sub,
                    label=body.label,
                    host=body.host,
                )
                conn.commit()
        except keymint.KeyLimitExceeded as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RuntimeError as exc:
            # DSN misconfiguration surfaced as a clean 500 envelope.
            logger.error("provision-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:  # noqa: BLE001 - close the envelope around unexpected DB errors
            logger.exception("provision-key: failed to mint key")
            raise HTTPException(status_code=500, detail="failed to provision key") from exc

        return {
            "api_key": plaintext,
            "key_id": key_id,
            "tenant_id": sub,
            "user_id": sub,
        }

    @app.get("/keys")
    def list_keys(
        claims: dict = Depends(require_user),
        include_revoked: bool = Query(
            False, description="If true, include revoked keys in the listing."
        ),
    ) -> dict:
        """List API keys provisioned for the authenticated user.

        Returns metadata only; plaintext keys are never stored or returned after
        the initial ``/provision-key`` call.
        """
        sub = claims["sub"]
        try:
            with _db_engine().connect() as conn:
                keys = keymint.list_keys(conn, sub, include_revoked=include_revoked)
        except RuntimeError as exc:
            logger.error("list-keys: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("list-keys: failed to list keys")
            raise HTTPException(status_code=500, detail="failed to list keys") from exc

        return {"keys": keys}

    @app.delete("/keys/{key_id}")
    def revoke_key(
        key_id: str = Path(..., description="The provisioned key id to revoke."),
        claims: dict = Depends(require_user),
    ) -> dict:
        """Revoke a provisioned key owned by the authenticated user."""
        sub = claims["sub"]
        try:
            with _db_engine().connect() as conn:
                revoked = keymint.revoke_key(conn, key_id, sub)
                conn.commit()
        except RuntimeError as exc:
            logger.error("revoke-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("revoke-key: failed to revoke key")
            raise HTTPException(status_code=500, detail="failed to revoke key") from exc

        if not revoked:
            raise HTTPException(status_code=404, detail="key not found")
        return {"revoked": True}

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
