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

This module keeps the infrastructure (engine/repo singletons, lifespan), the
auth resolver, hardening wiring, ``/health`` and ``/ready``. The routes live in
route modules, each exposing ``create_router(**factories)``:

* :mod:`.app_routes_auth` — ``/login``, ``/refresh``, ``/tenant``, ``/magic-link``;
* :mod:`.app_routes_agent` — ``/agent``, ``/prompt-templates*``;
* :mod:`.app_routes_keys` — ``/provision-key``, ``/keys*`` and the team-key mint helpers;
* :mod:`.app_routes_teams` — ``/teams``, members, role, remove, retention;
* :mod:`.app_routes_invites` — team invites and their accept/decline.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException

from extensions.auth import apikey as sk_auth
from extensions.auth import principal as auth_principal
from extensions.memory import (
    db,
    prompt_templates,  # noqa: F401 - tests patch app.prompt_templates
)
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.ragflow_index import RagflowIndex
from extensions.memory.repo import MemoryRepo

from . import orchestrator  # noqa: F401 - tests patch app.orchestrator
from .auth import jwt_verify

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

    from . import (
        app_routes_agent,
        app_routes_auth,
        app_routes_invites,
        app_routes_keys,
        app_routes_teams,
    )

    # Factories are lambdas so monkeypatching app._db_engine / _memory_repo / RagflowIndex still works.
    engine = lambda: _db_engine()
    app.include_router(app_routes_auth.create_router(principal=require_principal))
    app.include_router(
        app_routes_agent.create_router(
            engine=engine, repo=lambda: _memory_repo(), agent_principal=require_agent_principal
        )
    )
    app.include_router(app_routes_keys.create_router(engine=engine, principal=require_principal))
    app.include_router(
        app_routes_teams.create_router(
            engine=engine, index=lambda: RagflowIndex.from_env(), principal=require_principal
        )
    )
    app.include_router(app_routes_invites.create_router(engine=engine, principal=require_principal))

    return app
