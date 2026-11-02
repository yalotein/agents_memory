"""FastAPI app factory for the orchestrator front door (auth/login seam).

This module assembles the *real* authenticated front door for the orchestrator:

* it wires whichever hardening middleware are present in this checkout
  (:func:`tracing.add_tracing`, :func:`error_handlers.add_error_handlers`,
  :func:`rate_limit.add_rate_limiting`), each guarded so a missing or awkward
  one never breaks startup;
* it mounts the auth routes built on the :mod:`auth` package: ``/login`` and
  ``/refresh`` broker Supabase GoTrue (optional backend), ``/tenant`` resolves
  the caller's tenant, and ``/agent`` is the Bearer-verified entry point for
  deterministic memory and optional model-backed LangGraph modes.

Authentication is Postgres-native with an optional Supabase JWT plane
(user directive, A1): :func:`require_principal` dispatches the presented
``Authorization: Bearer …`` credential — an ``sk_am_`` API key verifies
against the Postgres ``api_keys`` table (``AGENTS_MEMORY_DSN``, hashed at
rest) and is the PRIMARY path, usable with no other config; any other bearer
is treated as a Supabase user JWT and verified remotely via GoTrue
(``/auth/v1/user``) ONLY when ``SUPABASE_URL`` + ``SUPABASE_ANON_KEY`` are
configured — otherwise it fails closed with a clean **503**. Both planes
resolve to the one canonical :class:`~extensions.auth.principal.Principal`.
**Shared-scope (team) keys split by route**: one private resolver
(:func:`_resolve_principal`) backs two thin dependencies that differ ONLY in
the final shared-scope check — :func:`require_principal` (bound by ``/tenant``,
``/keys``, ``/provision-key``) still rejects team keys with **403**, while
:func:`require_agent_principal` (bound ONLY by ``/agent``) admits them and runs
the step over the shared team namespace (M3). ``/provision-key`` can mint team
keys for team members via its optional ``team`` field (uniform 404 on any mint
refusal, design §4.3).

Configuration is entirely environment-driven and read **at request time**, not
at import/construction time: ``create_app`` builds a fully functional app with
no environment set. No secrets are ever embedded here.

The LangGraph/RAG path is partial: it recalls and persists scoped memory,
retrieves tenant-bound corpus passages, validates citations, and can request
read-only follow-up retrieval through RAGFlow MCP. It does not yet implement
the complete designed Agent workflow or durable graph checkpoints. The default
``/agent`` mode remains the deterministic memory slice.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from extensions.auth import apikey as sk_auth
from extensions.auth import principal as auth_principal
from extensions.memory import db, keymint, prompt_templates, retention, teams
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import MemoryError as MemoryDomainError
from extensions.memory.ragflow_index import RagflowIndex
from extensions.memory.repo import MemoryRepo

from . import orchestrator
from .auth import gotrue, jwt_verify, provisioning
from .auth.jwt_verify import AuthError

logger = logging.getLogger("langchain_agent.app")

SERVICE_NAME = "langchain-agent"


def _db_engine() -> sa.Engine:
    """Lazy singleton SQLAlchemy engine for the memory store (``AGENTS_MEMORY_DSN``).

    Created on first call and cached on the function object (typed via ``vars``
    so no ``type: ignore`` is needed). Routes are import-safe because the DSN is
    only read when a DB-backed endpoint runs. Tests reset the cache with
    ``monkeypatch.delattr(app._db_engine, "_engine", raising=False)``.
    """
    engine: sa.Engine | None = vars(_db_engine).get("_engine")
    if engine is None:
        url = resolve_dsn(APP_DSN_ENV)
        # Bound connections: recycle after 30 min to dodge silent TCP drops
        # behind load balancers / NAT / reverse proxies. The engine itself is
        # built by the shared store factory (search_path-pinned, CQ-02).
        engine = db.create_engine(url, pool_pre_ping=True, pool_recycle=1800)
        vars(_db_engine)["_engine"] = engine
    return engine


def _memory_repo() -> MemoryRepo:
    """Lazy singleton :class:`MemoryRepo` for the agent step (``AGENTS_MEMORY_DSN``).

    Same DSN contract as :func:`_db_engine` (runtime ``am_app`` role), built over
    the SHARED engine so the app keeps a single connection pool (``MemoryRepo``
    pins ``search_path`` per connection and the app engine already sets it).
    Raises :class:`RuntimeError` when the DSN is unconfigured — callers map that
    to the closed 500 envelope.
    """
    repo: MemoryRepo | None = vars(_memory_repo).get("_repo")
    if repo is None:
        from extensions.memory.ragflow_index import RagflowIndex

        repo = MemoryRepo(engine=_db_engine(), index=RagflowIndex.from_env())
        vars(_memory_repo)["_repo"] = repo
    return repo


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """App lifespan: on shutdown, dispose the lazy memory singletons (REL-05).

    :func:`_db_engine` / :func:`_memory_repo` cache their objects on the
    function object on first DB use; without this hook the SQLAlchemy
    connection pool would leak past app shutdown and test boundaries. Both
    caches are popped (not just disposed) so a later ``create_app()`` /
    TestClient in the same process rebuilds them cleanly. Disposal is
    idempotent — the repo is built over the shared engine, so whichever
    disposes first wins and the second is a no-op.
    """
    yield
    repo = vars(_memory_repo).pop("_repo", None)
    if repo is not None:
        repo.dispose()
    engine = vars(_db_engine).pop("_engine", None)
    if engine is not None:
        engine.dispose()


def _api_key_identity(presented: str) -> sk_auth.Identity:
    """Resolve a presented ``sk_am_`` key to its :class:`Identity` via Postgres.

    PRIMARY auth path (A1): the same hashed-key verification the memory MCP
    server uses, over the same ``AGENTS_MEMORY.api_keys`` table
    (``AGENTS_MEMORY_DSN``). Verification is keyed by the key's sha256 hash —
    the plaintext is never stored or logged.

    Fails closed: unknown/revoked/malformed → :class:`~extensions.auth.apikey.AuthError`
    (mapped to 401 by :func:`require_principal`); DSN unset → :class:`RuntimeError`
    (500); store unreachable → the SQLAlchemy error (500). The two error layers
    are kept distinct so "auth backend down" never looks like "bad key".
    """
    from sqlalchemy import text

    def lookup(key_hash: str) -> sk_auth.KeyRecord | None:
        with _db_engine().connect() as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT key_hash, tenant, user_id, status
                    FROM {db.SCHEMA}.api_keys
                    WHERE key_hash = :key_hash
                    """
                ),
                {"key_hash": key_hash},
            ).first()
        if row is None:
            return None
        status = sk_auth.KeyStatus.ACTIVE if row.status == "active" else sk_auth.KeyStatus.REVOKED
        return sk_auth.KeyRecord(
            key_hash=row.key_hash,
            identity=sk_auth.Identity(tenant=row.tenant, user=row.user_id),
            status=status,
        )

    return sk_auth.verify_key(presented, lookup)


def _resolve_principal(
    authorization: str | None, *, admit_shared: bool
) -> tuple[auth_principal.Principal, dict]:
    """Private resolver shared by :func:`require_principal` and
    :func:`require_agent_principal` — DRY: both dependencies resolve identity
    through this ONE body; only the final shared-scope check differs
    (``admit_shared``).

    Dispatches on the credential shape — ONE Authorization header, two
    optional auth planes:

    * ``Bearer sk_am_…``  → Postgres api-key verification (PRIMARY; works with
      only ``AGENTS_MEMORY_DSN`` configured). Yields
      ``Principal(auth_method="api_key")`` and a synthesized claims dict
      ``{"sub": user_id, "am_api_key": True}`` so downstream routes keep one
      contract. **Shared-scope identities rejected unless ``admit_shared``**:
      a team key (``tenant != user``) gets a clean **403** — the management
      routes never act on a shared-scope principal (design §4.3, threats
      T2/T11); only ``/agent`` opts in via :func:`require_agent_principal`.
    * any other Bearer     → the OPTIONAL remote-GoTrue JWT path, enabled only
      when ``SUPABASE_URL`` + ``SUPABASE_ANON_KEY`` are set. Not configured →
      clean **503** (the JWT backend is not provisioned; this is not a crash).
      Yields ``Principal(auth_method="jwt")`` and the verified GoTrue claims.
      The JWT plane always resolves ``tenant == user``, so ``admit_shared``
      never changes its outcome.

    Fail-closed matrix: no header / wrong scheme / empty credential → 401;
    unknown or revoked key → 401; shared-scope (team) key with
    ``admit_shared=False`` → 403; DSN unset under an sk_am_ bearer → 500;
    store unreachable → 500. The key is never echoed into any error message.
    """
    from fastapi import HTTPException

    if not isinstance(authorization, str):
        authorization = None
    if not authorization:
        raise HTTPException(status_code=401, detail="missing Authorization header")
    scheme, _, credential = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        raise HTTPException(status_code=401, detail="invalid Authorization header")
    credential = credential.strip()

    if credential.startswith(sk_auth.DEFAULT_PREFIX):
        try:
            identity = _api_key_identity(credential)
        except sk_auth.AuthError as exc:
            # Stable reason codes (unknown/revoked/...) — never echo the key.
            raise HTTPException(status_code=401, detail=f"invalid API key ({exc.reason})") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except sa.exc.SQLAlchemyError as exc:
            logger.error("api-key auth: memory store unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=500, detail="memory store unavailable") from exc
        principal = auth_principal.principal_from_identity(identity)
        if identity.tenant != identity.user and not admit_shared:
            # require_principal's routes (/tenant, /keys, /provision-key) never
            # act on a shared-scope principal: this ONE check closes the
            # confused-deputy mint and the removed-member /tenant oracle
            # (T2/T11). /agent alone binds require_agent_principal, which
            # admits team keys and runs the step over the shared team
            # namespace (M3).
            raise HTTPException(
                status_code=403,
                detail="shared-scope API keys are not accepted here; use a personal key",
            )
        # One claims contract downstream: sub is the accountable member's id
        # (== tenant for every personal key; the member sub under a team key,
        # derived from user_id, not the team namespace, per design §4.3).
        return principal, {"sub": principal.user_id, "am_api_key": True}

    try:
        # Called through the module so tests can monkeypatch jwt_verify.verify_token.
        claims = jwt_verify.verify_token(credential)
    except jwt_verify.AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return auth_principal.principal_from_claims(claims), claims


def require_principal(authorization: str | None = None):
    """FastAPI dependency: Bearer auth → ``(Principal, claims)`` — management
    routes only (``/tenant``, ``/keys``, ``/provision-key``).

    Identical resolution to :func:`require_agent_principal` (one shared
    resolver, :func:`_resolve_principal`) with ONE difference: shared-scope
    (team) keys are rejected with a clean **403** here. Team keys may mint
    nothing, list nothing, and resolve no tenant over HTTP — the wedge/CLI
    planes own those flows (design §4.3, threats T2/T11). ``/agent`` is bound
    by :func:`require_agent_principal` instead.

    Bound as a FastAPI ``Header`` dependency at import time (same lazy-binding
    pattern as :func:`~extensions.custom_services.langchain_agent.auth.jwt_verify.require_user`).
    """
    return _resolve_principal(authorization, admit_shared=False)


def require_agent_principal(authorization: str | None = None):
    """FastAPI dependency: Bearer auth → ``(Principal, claims)`` — bound ONLY
    by ``POST /agent`` (M3).

    Identical resolution to :func:`require_principal` (one shared resolver,
    :func:`_resolve_principal`) with ONE difference: shared-scope (team) keys
    are ADMITTED, and the step runs over the shared team namespace —
    ``tenant_id`` is the team, ``user_id``/``principal_id`` stay the member's
    sub, and the orchestrator builds a shared scope via
    :func:`extensions.memory.scopes.scope_for` (team-wide recall, member
    attribution on writes, one event group per (team, namespace, thread)).

    Bound as a FastAPI ``Header`` dependency at import time (same lazy-binding
    pattern as :func:`require_principal`).
    """
    return _resolve_principal(authorization, admit_shared=True)


# Bind the FastAPI Header default at import time (see jwt_verify.require_user).
try:  # pragma: no cover - exercised indirectly via TestClient
    from fastapi import Header as _Header

    _AUTHORIZATION_HEADER = _Header(default=None, alias="Authorization")
    require_principal.__defaults__ = (_AUTHORIZATION_HEADER,)
    require_agent_principal.__defaults__ = (_AUTHORIZATION_HEADER,)
except Exception:  # pragma: no cover - FastAPI is a core dep; defensive only
    logger.debug("FastAPI Header default binding failed", exc_info=True)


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
    """A message for the agent, with the conversation scope (``session_id`` alias)."""

    message: str = Field(
        ...,
        min_length=1,
        max_length=8192,
        description="The user's message to the agent (at most 8192 characters).",
    )
    session_id: str | None = Field(
        default=None,
        description=(
            "Conversation scope (canonical thread_id alias, M4). Required in "
            "practice: the agent step is fail-closed and a missing scope is "
            "rejected with 400 rather than run unscoped."
        ),
    )
    prompt_template_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional authenticated-scope prompt template for model-backed mode.",
    )


class PromptTemplateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    prompt: str = Field(..., min_length=1, max_length=16000)


class MagicLinkRequest(BaseModel):
    """Email address to send a Supabase magic-link/OTP to."""

    email: str = Field(..., description="User email address.")


class ProvisionKeyRequest(BaseModel):
    """Optional metadata when provisioning a new ``sk_am_`` API key."""

    label: str | None = Field(
        default=None,
        max_length=256,
        description="Human-readable label for the key (e.g. 'claude-code').",
    )
    host: str | None = Field(
        default=None,
        max_length=256,
        description="Host name/identifier where the key will be used.",
    )
    team: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Optional team scope id ('team_<32 hex>'). When set, the minted key "
            "operates on the TEAM memory namespace; the caller must be a team "
            "member. An unknown team and a non-membership are deliberately "
            "indistinguishable (404, T2)."
        ),
    )


class CreateTeamRequest(BaseModel):
    """Optional metadata when creating a team (M2)."""

    display_name: str | None = Field(
        default=None,
        max_length=256,
        description="Human-readable team name; the team id is generated.",
    )


class CreateInviteRequest(BaseModel):
    """One team invite (M2): who is invited, and with which membership role."""

    invitee_sub: str = Field(
        ...,
        min_length=1,
        max_length=256,
        description="The invited user's sub (GoTrue id).",
    )
    role: str = Field(
        ...,
        description="Membership role offered: 'owner' or 'member'.",
    )


class ChangeRoleRequest(BaseModel):
    """A membership role change (M2): the new role for one team member."""

    role: str = Field(
        ...,
        description="The new role: 'owner' or 'member'.",
    )


class AddTeamMemberRequest(BaseModel):
    """A direct team membership grant for an authenticated team owner."""

    user_id: str = Field(
        ...,
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._@-]*$",
        description="GoTrue sub using the same safe identity characters as the CLI.",
    )
    role: Literal["owner", "member"] = "member"


class SetTeamRetentionRequest(BaseModel):
    """Retention policy written by an authenticated team owner."""

    days: int = Field(..., ge=1, description="Positive retention window in days.")


# --------------------------------------------------------------------------- #
# Team-key minting helpers (design §4.3, threat T2)                           #
# --------------------------------------------------------------------------- #

# ONE failure envelope for every team-scope mint refusal: an unknown team, a
# non-membership, and the SQL trigger's backstop violation are deliberately
# indistinguishable — team existence is never observable to outsiders.
_TEAM_NOT_FOUND_DETAIL = "team not found"

# Both messages raised by migration 0005's api_keys_shared_scope_check trigger
# (kept verbatim so the route can recognize the backstop violation).
_SHARED_SCOPE_TRIGGER_MESSAGES = (
    "shared-scope key requires membership",
    "shared-scope key tenant must be a team id",
)


class _TeamScopeUnavailable(Exception):
    """Control flow: the team membership assert failed. Never rendered to the
    caller — the route maps it (and the SQL trigger backstop) to one uniform
    404-shaped envelope."""


def _is_shared_scope_trigger_error(exc: BaseException) -> bool:
    """True when a DB error is migration 0005's trigger rejecting a
    shared-scope key write. Recognized by the trigger's generic message text
    (both arms), never by error type alone — anything else stays a 500."""
    text = f"{exc} {getattr(exc, 'orig', '')}"
    return any(marker in text for marker in _SHARED_SCOPE_TRIGGER_MESSAGES)


def _assert_team_membership(conn: sa.Connection, team: str, user_id: str) -> None:
    """Assert ``memberships(team, user_id)`` exists for a team-key mint.

    Raises :class:`_TeamScopeUnavailable` for BOTH an unknown team and a
    non-membership — a single indistinguishable refusal (T2). The 0005 SQL
    trigger remains the authoritative backstop on the INSERT itself.
    """
    row = conn.execute(
        sa.text(
            f"SELECT 1 FROM {db.SCHEMA}.memberships WHERE tenant = :tenant AND user_id = :user_id"
        ),
        {"tenant": team, "user_id": user_id},
    ).first()
    if row is None:
        raise _TeamScopeUnavailable(team)


def _team_owner_or_404(conn: sa.Connection, *, team: str, sub: str) -> None:
    """Owner gate for the M2 team-admin routes: the caller must hold an owner
    membership for ``team``. An unknown team, a non-membership, and a
    non-owner caller are deliberately indistinguishable — the same 404
    envelope, so the routes never leak team existence (design §4.3, T2).
    """
    row = conn.execute(
        sa.text(
            f"SELECT role FROM {db.SCHEMA}.memberships "
            "WHERE tenant = :tenant AND user_id = :user_id"
        ),
        {"tenant": team, "user_id": sub},
    ).first()
    if row is None or row.role != "owner":
        raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL)


# One 409 detail for both last-owner refusals (remove / demote). It never
# names the team beyond the request path — a role conflict on a team the
# caller demonstrably belongs to is fine to distinguish (unlike existence).
_LAST_OWNER_DETAIL = "cannot remove or demote the team's last owner"


def _respond_invite(invite_id: str, *, accept: bool, auth: tuple) -> dict:
    """Shared body of ``POST /invites/{invite_id}/accept`` and ``/decline``.

    The caller IS the responder: the membership (on accept) is created with
    the caller's sub, so no third party can respond to someone else's invite.
    Every failure — missing invite, wrong responder, already responded,
    membership collision — collapses to the ONE closed teams.
    :class:`~extensions.memory.teams.InviteNotFoundError`, mapped to the
    team-not-found 404 envelope (T2: an invite id is never an oracle).
    """
    principal, _claims = auth
    sub = principal.user_id
    try:
        with _db_engine().connect() as conn:
            result = teams.respond_invite(
                conn, invite_id=invite_id, responder_sub=sub, accept=accept
            )
            conn.commit()
    except teams.InviteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
    except RuntimeError as exc:
        logger.error("respond-invite: DSN not configured: %s", exc)
        raise HTTPException(status_code=500, detail="memory store not configured") from exc
    except Exception as exc:
        logger.exception("respond-invite: failed to respond to invite")
        raise HTTPException(status_code=500, detail="failed to respond to invite") from exc

    return {
        "invite_id": result["invite_id"],
        "team": result["tenant"],
        "status": result["status"],
    }


# --------------------------------------------------------------------------- #
# Agent extension point                                                       #
# --------------------------------------------------------------------------- #


def _run_agent(
    claims: dict,
    tenant: dict,
    message: str,
    session_id: str | None,
    principal: auth_principal.Principal,
    prompt_template_id: str | None = None,
) -> dict:
    """Run the selected agent mode behind ``POST /agent``.

    The default ``memory`` mode runs the deterministic M6 slice. Optional
    ``llm`` mode uses the LangGraph recall/respond/persist graph, tenant-bound
    RAGFlow corpus, and restricted read-only RAGFlow MCP retrieval.
    """
    try:
        thread_id = auth_principal.resolve_thread_id(session_id=session_id)
    except auth_principal.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        repo = _memory_repo()
    except RuntimeError as exc:
        logger.error("agent: memory store not configured: %s", exc)
        raise HTTPException(status_code=500, detail="memory store not configured") from exc

    from .agent_graph import AgentUnavailable

    try:
        prompt_text = None
        if prompt_template_id:
            with _db_engine().connect() as conn:
                try:
                    template = prompt_templates.get_template(
                        conn,
                        sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                        prompt_template_id,
                    )
                except MemoryDomainError as exc:
                    status = 404 if exc.code.value == "NOT_FOUND" else 400
                    raise HTTPException(status_code=status, detail=exc.message) from exc
            if os.environ.get("AGENTS_MEMORY_AGENT_MODE", "memory") != "llm":
                raise HTTPException(
                    status_code=400,
                    detail="prompt templates require model-backed agent mode",
                )
            prompt_text = template["prompt"]
        step = orchestrator.run_agent_step(
            principal, thread_id, message, repo, prompt_template=prompt_text
        )
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "tenant_id": tenant["tenant_id"],
        "sub": claims["sub"],
        "principal_id": principal.principal_id,
        "session_id": session_id,
        "thread_id": step["thread_id"],
        "status": "accepted",
        "response": step["response"],
        "recalled": step["recalled"],
        "recorded_memory_id": step["recorded_memory_id"],
        "engine": step.get("engine", "memory-slice"),
        "citations": step.get("citations", []),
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
        from . import tracing

        if hasattr(tracing, "add_tracing"):
            tracing.add_tracing(app, service_name=SERVICE_NAME)
            wired.append("tracing")
    except Exception as exc:  # pragma: no cover - defensive; tracing is present
        logger.warning("tracing middleware not wired: %s", exc)

    # Rate limiting: token-bucket + sliding-window + per-IP, in-process only.
    try:
        from . import rate_limit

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
        from . import error_handlers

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
        description=(
            "Authenticated front door: Postgres-native sk_am_ API-key auth "
            "(primary) with an optional Supabase-JWT plane."
        ),
        version="0.1.0",
        lifespan=_lifespan,
    )

    _wire_hardening(app)

    from extensions.memory.web_api import create_router

    app.include_router(create_router())

    from .web_admin import create_router as create_admin_router

    app.include_router(create_admin_router(_db_engine, require_principal))

    from .a2a_web import create_router as create_a2a_web_router

    app.include_router(create_a2a_web_router(require_agent_principal))

    @app.get("/health")
    def health() -> dict:
        """Liveness probe. Never touches auth or config."""
        return {"status": "ok", "service": SERVICE_NAME}

    @app.get("/ready")
    def ready() -> dict:
        """Readiness verifies the memory schema using the runtime role."""
        try:
            with _db_engine().connect() as conn:
                conn.execute(sa.text(f"SELECT 1 FROM {db.SCHEMA}.api_keys WHERE false"))
                conn.execute(sa.text(f"SELECT 1 FROM {db.SCHEMA}.teams WHERE false"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Memory schema is not ready") from exc
        return {"status": "ready", "service": SERVICE_NAME}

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
    def tenant(auth=Depends(require_principal)) -> dict:
        """Resolve the verified caller to their tenant record.

        Accepts EITHER auth plane (``Depends(require_principal)``): a Supabase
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

    @app.post("/agent")
    def agent(body: AgentRequest, auth=Depends(require_agent_principal)) -> dict:
        """Authenticated, tenant-scoped, memory-owning entry point for the agent.

        Verifies the bearer credential (sk_am_ key against Postgres, or a
        Supabase JWT remotely when configured), resolves the M4 canonical
        principal, then runs the configured agent step: by default it recalls
        memories scoped ``(tenant, thread_id)`` (the whole team under a team
        key), composes a deterministic response, and persists the interaction;
        optional ``llm`` mode uses the model-backed LangGraph graph. Both use
        the shared memory repo seam (see :mod:`orchestrator`); ``llm`` mode may
        retrieve tenant-bound corpus passages through the read-only RAGFlow MCP
        tool and validate citations. Bound by
        :func:`require_agent_principal`: the
        ONE route that admits shared-scope (team) keys (M3); the response
        echoes ``tenant_id`` (team) and ``sub`` (member), which diverge under
        a team principal.
        """
        principal, claims = auth
        tenant_record = {"tenant_id": principal.tenant_id}
        return _run_agent(
            claims,
            tenant_record,
            body.message,
            body.session_id,
            principal,
            body.prompt_template_id,
        )

    @app.get("/prompt-templates")
    def list_prompt_templates(auth=Depends(require_agent_principal)) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                return prompt_templates.list_templates(
                    conn, sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)
                )
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @app.post("/prompt-templates")
    def create_prompt_template(
        body: PromptTemplateRequest, auth=Depends(require_agent_principal)
    ) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.create_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    body.name,
                    body.prompt,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = 409 if exc.code.value == "CONFLICT" else 400
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @app.put("/prompt-templates/{template_id}")
    def update_prompt_template(
        template_id: str, body: PromptTemplateRequest, auth=Depends(require_agent_principal)
    ) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.update_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    template_id,
                    name=body.name,
                    prompt=body.prompt,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = (
                404
                if exc.code.value == "NOT_FOUND"
                else (409 if exc.code.value == "CONFLICT" else 400)
            )
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @app.delete("/prompt-templates/{template_id}")
    def delete_prompt_template(template_id: str, auth=Depends(require_agent_principal)) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.delete_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    template_id,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = 404 if exc.code.value == "NOT_FOUND" else 400
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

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
    def provision_key(body: ProvisionKeyRequest, auth=Depends(require_principal)) -> dict:
        """Mint a fresh ``sk_am_`` API key scoped to the authenticated identity.

        Gated by either auth plane (JWT session or — Postgres-native mode — an
        existing ``sk_am_`` key of the same identity, which may mint siblings
        scoped to its own namespace). The plaintext key is returned exactly
        once. ``sub`` is always the caller's ``user_id`` — never a team
        namespace.

        With ``team`` set, the minted key carries ``tenant = team`` and
        ``tenant_origin = 'team'``: it resolves to
        ``Identity(tenant=team, user=sub)`` and every verb under it operates
        on the team namespace (design §4.3). Minting asserts the caller's
        membership first; an unknown team, a non-membership, and the SQL
        trigger's backstop violation all return the SAME 404-shaped envelope
        (never a 500-with-detail, never distinguishable — T2). Team keys never
        mint here (403 gate in :func:`require_principal`); the one route that
        admits a team key is ``/agent`` (:func:`require_agent_principal`, M3).
        """
        principal, _claims = auth
        sub = principal.user_id
        team = body.team
        try:
            with _db_engine().connect() as conn:
                if team:
                    _assert_team_membership(conn, team, sub)
                    plaintext, key_id = keymint.mint_key(
                        conn,
                        sub=sub,
                        tenant=team,
                        user=sub,
                        label=body.label,
                        host=body.host,
                        tenant_origin="team",
                    )
                    tenant_id = team
                else:
                    plaintext, key_id = keymint.mint_key(
                        conn,
                        sub=sub,
                        tenant=sub,
                        user=sub,
                        label=body.label,
                        host=body.host,
                    )
                    tenant_id = sub
                conn.commit()
        except _TeamScopeUnavailable:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL)
        except keymint.KeyLimitExceeded as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RuntimeError as exc:
            # DSN misconfiguration surfaced as a clean 500 envelope.
            logger.error("provision-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except sa.exc.DBAPIError as exc:
            if _is_shared_scope_trigger_error(exc):
                # Backstop mapped to the identical 404 shape — never a
                # 500-with-detail that would distinguish or leak (T2).
                raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
            logger.exception("provision-key: failed to mint key")
            raise HTTPException(status_code=500, detail="failed to provision key") from exc
        except Exception as exc:
            logger.exception("provision-key: failed to mint key")
            raise HTTPException(status_code=500, detail="failed to provision key") from exc

        return {
            "api_key": plaintext,
            "key_id": key_id,
            "tenant_id": tenant_id,
            "user_id": sub,
        }

    @app.get("/keys")
    def list_keys(
        auth=Depends(require_principal),
        include_revoked: bool = Query(
            False, description="If true, include revoked keys in the listing."
        ),
    ) -> dict:
        """List API keys provisioned for the authenticated identity.

        Accepts either auth plane (sk_am_ or JWT). Returns metadata only;
        plaintext keys are never stored or returned after
        the initial ``/provision-key`` call.
        """
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                keys = keymint.list_keys(conn, sub, include_revoked=include_revoked)
        except RuntimeError as exc:
            logger.error("list-keys: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-keys: failed to list keys")
            raise HTTPException(status_code=500, detail="failed to list keys") from exc

        return {"keys": keys}

    @app.delete("/keys/{key_id}")
    def revoke_key(
        key_id: str = Path(..., description="The provisioned key id to revoke."),
        auth=Depends(require_principal),
    ) -> dict:
        """Revoke a provisioned key owned by the authenticated identity."""
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                revoked = keymint.revoke_key(conn, key_id, sub)
                conn.commit()
        except RuntimeError as exc:
            logger.error("revoke-key: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("revoke-key: failed to revoke key")
            raise HTTPException(status_code=500, detail="failed to revoke key") from exc

        if not revoked:
            raise HTTPException(status_code=404, detail="key not found")
        return {"revoked": True}

    # ------------------------------------------------------------------ #
    # M2: self-serve team admin + invites (design §4.2/§4.3)             #
    # Every route binds require_principal: personal keys/JWT only — team  #
    # keys get the 403 gate. Owner-only routes fail closed through        #
    # _team_owner_or_404; invite responses fail closed through the ONE    #
    # closed teams.InviteNotFoundError → the team-not-found envelope.     #
    # ------------------------------------------------------------------ #

    @app.post("/teams")
    def create_team(body: CreateTeamRequest, auth=Depends(require_principal)) -> dict:
        """Create a team; the caller becomes its first owner (M2)."""
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                team = teams.create_team(conn, display_name=body.display_name, created_by=sub)
                conn.commit()
        except RuntimeError as exc:
            logger.error("create-team: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("create-team: failed to create team")
            raise HTTPException(status_code=500, detail="failed to create team") from exc

        return {
            "team": team["tenant"],
            "display_name": team["display_name"],
            "created_by": team["created_by"],
        }

    @app.get("/teams")
    def list_my_teams(auth=Depends(require_principal)) -> dict:
        """List only teams where the authenticated user has a membership."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                rows = teams.list_teams_for_user(conn, principal.user_id)
        except RuntimeError as exc:
            logger.error("list-teams: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-teams: failed to list memberships")
            raise HTTPException(status_code=500, detail="failed to list teams") from exc
        return {"teams": rows}

    @app.get("/teams/{tenant}/members")
    def list_team_members(tenant: str, auth=Depends(require_principal)) -> dict:
        """List members only to a current team member; outsiders get closed 404."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                _assert_team_membership(conn, tenant, principal.user_id)
                rows = teams.list_members(conn, tenant)
        except _TeamScopeUnavailable as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except teams.TeamNotFoundError as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except RuntimeError as exc:
            logger.error("list-team-members: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("list-team-members: failed to list members")
            raise HTTPException(status_code=500, detail="failed to list team members") from exc
        return {"members": rows}

    @app.post("/teams/{tenant}/members")
    def add_team_member(
        tenant: str,
        body: AddTeamMemberRequest,
        auth=Depends(require_principal),
    ) -> dict:
        """Grant a membership only when the authenticated caller owns the team."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=principal.user_id)
                result = teams.add_member(
                    conn,
                    team=tenant,
                    user_id=body.user_id,
                    role=body.role,
                    created_by=principal.user_id,
                )
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipExistsError as exc:
            raise HTTPException(status_code=409, detail="member already exists") from exc
        except teams.TeamNotFoundError as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            logger.error("add-team-member: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("add-team-member: failed to add member")
            raise HTTPException(status_code=500, detail="failed to add team member") from exc
        return {"team": result["tenant"], "user_id": result["user_id"], "role": result["role"]}

    @app.post("/teams/{tenant}/invites")
    def create_invite(
        tenant: str, body: CreateInviteRequest, auth=Depends(require_principal)
    ) -> dict:
        """Open a team invite — owner-only (M2).

        An unknown team, a non-membership, and a non-owner caller are
        indistinguishable (404 via :func:`_team_owner_or_404`, T2). An
        already-member invitee and a duplicate open invite are 409s; a bad
        role value is a 400.
        """
        principal, _claims = auth
        sub = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=sub)
                invite = teams.create_invite(
                    conn,
                    team=tenant,
                    invitee_sub=body.invitee_sub,
                    role=body.role,
                    invited_by=sub,
                )
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipExistsError as exc:
            raise HTTPException(status_code=409, detail="user is already a member") from exc
        except teams.InviteExistsError as exc:
            raise HTTPException(
                status_code=409, detail="an open invite already exists for this user"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            logger.error("create-invite: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("create-invite: failed to create invite")
            raise HTTPException(status_code=500, detail="failed to create invite") from exc

        return {
            "invite_id": invite["invite_id"],
            "team": invite["tenant"],
            "invitee_sub": invite["invitee_sub"],
            "role": invite["role"],
            "invited_by": invite["invited_by"],
        }

    @app.post("/invites/{invite_id}/accept")
    def accept_invite(invite_id: str, auth=Depends(require_principal)) -> dict:
        """Accept one invite — the invitee only (M2)."""
        return _respond_invite(invite_id, accept=True, auth=auth)

    @app.post("/invites/{invite_id}/decline")
    def decline_invite(invite_id: str, auth=Depends(require_principal)) -> dict:
        """Decline one invite — the invitee only (M2)."""
        return _respond_invite(invite_id, accept=False, auth=auth)

    @app.post("/teams/{tenant}/members/{sub}/role")
    def change_member_role(
        tenant: str, sub: str, body: ChangeRoleRequest, auth=Depends(require_principal)
    ) -> dict:
        """Change one member's role — owner-only (M2).

        The last-owner demote is a distinguishable 409 (a role conflict on a
        team the caller demonstrably belongs to — not an existence leak); a
        non-member target is a plain member-not-found 404.
        """
        principal, _claims = auth
        caller = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=caller)
                result = teams.change_role(
                    conn, team=tenant, user_id=sub, role=body.role, actor=caller
                )
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipNotFoundError as exc:
            raise HTTPException(status_code=404, detail="member not found") from exc
        except teams.LastOwnerError as exc:
            raise HTTPException(status_code=409, detail=_LAST_OWNER_DETAIL) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            logger.error("change-role: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("change-role: failed to change role")
            raise HTTPException(status_code=500, detail="failed to change role") from exc

        return {
            "team": result["tenant"],
            "user_id": result["user_id"],
            "role": result["role"],
        }

    @app.delete("/teams/{tenant}/members/{sub}")
    def remove_member(tenant: str, sub: str, auth=Depends(require_principal)) -> dict:
        """Remove one member — owner-only (M2); the last-owner guard is a 409."""
        principal, _claims = auth
        caller = principal.user_id
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=caller)
                teams.remove_member(conn, team=tenant, user_id=sub, actor=caller)
                conn.commit()
        except HTTPException:
            raise
        except teams.MembershipNotFoundError as exc:
            raise HTTPException(status_code=404, detail="member not found") from exc
        except teams.LastOwnerError as exc:
            raise HTTPException(status_code=409, detail=_LAST_OWNER_DETAIL) from exc
        except RuntimeError as exc:
            logger.error("remove-member: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("remove-member: failed to remove member")
            raise HTTPException(status_code=500, detail="failed to remove member") from exc

        return {"removed": True}

    @app.post("/teams/{tenant}/retention")
    def set_team_retention(
        tenant: str,
        body: SetTeamRetentionRequest,
        auth=Depends(require_principal),
    ) -> dict:
        """Set the retention policy for a team the caller owns.

        The actor always comes from the verified principal; client-supplied
        audit identities are never accepted on this remote control-plane API.
        """
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                policy = retention.set_team_retention(
                    conn, team=tenant, days=body.days, actor=principal.user_id
                )
                conn.commit()
        except retention.TeamRetentionNotFound as exc:
            raise HTTPException(status_code=404, detail=_TEAM_NOT_FOUND_DETAIL) from exc
        except MemoryDomainError as exc:
            raise HTTPException(status_code=400, detail=exc.detail.message) from exc
        except RuntimeError as exc:
            logger.error("set-team-retention: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("set-team-retention: failed to set policy")
            raise HTTPException(status_code=500, detail="failed to set retention policy") from exc
        return policy

    @app.post("/teams/{tenant}/retention/enforce")
    def enforce_team_retention(
        tenant: str,
        auth=Depends(require_principal),
    ) -> dict:
        """Enforce retention for an owned team through the authenticated API."""
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                _team_owner_or_404(conn, team=tenant, sub=principal.user_id)
            summary = retention.enforce_team_retention(
                _db_engine(),
                RagflowIndex.from_env(),
                team=tenant,
                actor=principal.user_id,
            )
        except HTTPException:
            raise
        except MemoryDomainError as exc:
            raise HTTPException(status_code=400, detail=exc.detail.message) from exc
        except RuntimeError as exc:
            logger.error("enforce-team-retention: DSN not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except Exception as exc:
            logger.exception("enforce-team-retention: failed to enforce policy")
            raise HTTPException(status_code=500, detail="failed to enforce retention") from exc
        return summary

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
