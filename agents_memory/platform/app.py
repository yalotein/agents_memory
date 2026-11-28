"""FastAPI app factory for the orchestrator front door (auth/login seam).

This module assembles the *real* authenticated front door for the orchestrator:

* it wires whichever hardening middleware are present in this checkout
  (:func:`tracing.add_tracing`, :func:`rate_limit.add_rate_limiting`), each
  guarded so a missing or awkward one never breaks startup, always the one
  error envelope (:func:`error_handlers.add_error_handlers`), and the request
  body limit (:class:`body_limit.BodyLimit`, ``413`` past 1 MiB on ``/am/v1``);
* it mounts the auth routes built on the :mod:`auth` package: native
  sign-in (``/am/v1/auth/*``), ``/am/v1/me``, and ``/agent``, the
  Bearer-verified entry point for deterministic memory and optional
  model-backed LangGraph modes.

Authentication is Postgres-native (owner decision 7), resolved by
:mod:`.auth.live_principal` on EVERY authenticated route: an ``sk_am_`` bearer
goes through the memory server's ``KeyResolver`` on every request (hashed-key
lookup plus a live membership check for team keys, so a removed member gets
**404** at once, the same as the MCP guard); an ``ams_`` bearer is a native
session checked in Postgres; any other bearer is ``UNAUTHORIZED``. Team keys are accepted on ``/agent``,
``/prompt-templates*`` and ``/a2a/*`` (``require_live_principal``); the
management routes (``/tenant``, ``/keys*``, ``/provision-key``, ``/teams*``,
``/invites*``) bind ``require_personal_identity`` and return **403** for team
keys. ``/memory/tools*`` keeps the MCP guard over the same resolver.

Configuration is entirely environment-driven and read **at request time**, not
at import/construction time: ``create_app`` builds a fully functional app with
no environment set. No secrets are ever embedded here.

The LangGraph/RAG path is partial: it recalls and persists scoped memory,
retrieves tenant-bound corpus passages, validates citations, and can request
read-only follow-up retrieval through RAGFlow MCP. It does not yet implement
the complete designed Agent workflow or durable graph checkpoints. The default
``/agent`` mode remains the deterministic memory slice.

This module keeps the infrastructure (engine/repo singletons, lifespan),
hardening wiring, ``/health``, ``/ready``, the :class:`Page` cursor helper and
the OpenAPI ``bearerAuth`` scheme. Routes live in route modules:

* ``/am/v1`` (interface contract section 6): :mod:`.app_routes_auth` (session,
  password, magic-link and reset links, ``me``), :mod:`.app_routes_keys` (keys,
  rotate), ``web_api.create_tools_router`` (``/tools`` RPC, ``/workspaces``),
  :mod:`.app_routes_teams` (teams, members, transfer, retention),
  :mod:`.app_routes_datasets` (``/workspaces/{id}/datasets*``),
  :mod:`.app_routes_invites`, :mod:`.app_routes_agent` (``/agent/messages``) and
  :mod:`.a2a_web` (``/a2a/peers*``); every route declares ``x-am-credentials``.
  The 0.2 root aliases were removed in 0.3.0.
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import sqlalchemy as sa
from fastapi import APIRouter, FastAPI, Query

from agents_memory.memory import (
    db,
    prompt_templates,  # noqa: F401 - tests patch app.prompt_templates
    rls,
)
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, invalid_field
from agents_memory.memory.keyring import Keyring
from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.server import build_server, dispose_server_resources

from . import orchestrator  # noqa: F401 - tests patch app.orchestrator
from .auth import live_principal
from .body_limit import BodyLimit
from .error_handlers import add_error_handlers
from .mcp_http import McpHttpTransport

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
    Raises :class:`RuntimeError` when the DSN is unconfigured — the error handlers
    map that to ``STORE_UNAVAILABLE``.
    """
    repo: MemoryRepo | None = vars(_memory_repo).get("_repo")
    if repo is None:
        repo = MemoryRepo(engine=_db_engine(), index=RagflowIndex.from_env())
        vars(_memory_repo)["_repo"] = repo
    return repo


def _shared_index():
    """The shared repo's RAGFlow index (bound to that repo; its HTTP client closes on shutdown)."""
    return _memory_repo()._index


def _remote_tools_server():
    """A FastMCP server over the shared repo and its index, for a remote (HTTP) caller.

    Never loads an operator keyring or env key. The MCP transport builds one per lifespan
    (it changes the server's settings); the RPC route keeps one per shared repo.
    """
    return build_server(repo=_memory_repo(), keyring=Keyring(), env_credentials=False)


def _tools_server():
    """The ``/tools`` server, rebuilt when the shared repo is (after a shutdown disposed it)."""
    repo = _memory_repo()
    cached = vars(_tools_server).get("_server")
    if cached is None or cached[0] is not repo:
        cached = (repo, _remote_tools_server())
        vars(_tools_server)["_server"] = cached
    return cached[1]


@dataclass(frozen=True)
class Page:
    """One page of a list route; the cursor is the urlsafe base64 of the offset."""

    limit: int
    offset: int

    def wrap(self, rows: list[dict], key: str) -> dict:
        """``{key: rows[:limit], next_cursor}``; callers fetch ``limit + 1`` rows to detect a next page."""
        more = len(rows) > self.limit
        cursor = (
            base64.urlsafe_b64encode(str(self.offset + self.limit).encode()).decode()
            if more
            else None
        )
        return {key: rows[: self.limit], "next_cursor": cursor}


def page_params(limit: int = Query(50, ge=1, le=200), cursor: str | None = None) -> Page:
    """``limit`` (1..200) and an opaque ``cursor``; a malformed cursor is 400."""
    if cursor is None:
        return Page(limit=limit, offset=0)
    try:
        offset = int(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise invalid_field("cursor", "invalid") from exc
    if offset < 0:
        raise invalid_field("cursor", "invalid")
    return Page(limit=limit, offset=offset)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """App lifespan: on shutdown, dispose the lazy memory singletons (REL-05).

    :func:`_db_engine` / :func:`_memory_repo` cache their objects on the
    function object on first DB use; without this hook the SQLAlchemy
    connection pool would leak past app shutdown and test boundaries. Both
    caches are popped (not just disposed) so a later ``create_app()`` /
    TestClient in the same process rebuilds them cleanly. Disposal is
    idempotent — the repo is built over the shared engine, so whichever
    disposes first wins and the second is a no-op. The ``/tools`` route and the
    remote MCP transport (``/am/v1/mcp/``) run over that one repo, pool and
    index; the transport serves only while the lifespan is entered.
    """
    async with app.state.mcp_http.running():
        yield
    vars(_tools_server).pop("_server", None)
    repo = vars(_memory_repo).pop("_repo", None)
    if repo is not None:
        dispose_server_resources(
            repo, getattr(repo, "_index", None)
        )  # the engine pool and the index's HTTP client
    engine = vars(_db_engine).pop("_engine", None)
    if engine is not None:
        engine.dispose()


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

    app.state.wired_hardening = wired
    logger.info("hardening middleware wired: %s", ", ".join(wired) or "(none)")
    return wired


# --------------------------------------------------------------------------- #
# App factory                                                                 #
# --------------------------------------------------------------------------- #


def create_app() -> FastAPI:
    """Build the orchestrator FastAPI app: hardening middleware + auth routes.

    Constructs a fully functional app with **no environment required**. All
    configuration is read lazily by the routes at request time, so
    importing this module and calling ``create_app()`` is always safe (used by
    the import smoke test and by ``python -m`` startup alike).
    """
    live_principal.configure(lambda: _db_engine())
    app = FastAPI(
        title="agents_memory orchestrator",
        description=(
            "Authenticated front door: native accounts (ams_ session tokens) "
            "and sk_am_ access keys, both checked in Postgres."
        ),
        version="0.1.0",
        lifespan=_lifespan,
    )

    # Added first, so it sits innermost, just ahead of the routers: no route buffers more than
    # ``body_limit.MAX_BODY_BYTES`` of a request body (a larger one is a 413 answer).
    app.add_middleware(BodyLimit)
    _wire_hardening(app)
    # Added last, so its request-id middleware is outermost and the rate limiter sees the id.
    add_error_handlers(app)

    from agents_memory.memory.web_api import create_assets_router

    app.include_router(create_assets_router())
    # Remote MCP over bearer-authenticated streamable HTTP; mounted before any catch-all route.
    app.state.mcp_http = McpHttpTransport(lambda: _remote_tools_server())
    app.mount("/am/v1/mcp", app.state.mcp_http)

    @app.get("/health")
    async def health() -> dict:
        """Liveness probe. Never touches auth or config.

        ``async`` on purpose: a ``def`` route takes a worker thread, and a dead store holds
        every thread of the pool that the sync routes share, so the probe waited behind it."""
        return {"status": "ok", "service": SERVICE_NAME}

    @app.get("/ready")
    def ready() -> dict:
        """Readiness verifies the memory schema using the runtime role."""
        try:
            with rls.connect(_db_engine(), tenant=None, user=None) as conn:
                conn.execute(sa.text(f"SELECT 1 FROM {db.SCHEMA}.api_keys WHERE false"))
                conn.execute(sa.text(f"SELECT 1 FROM {db.SCHEMA}.teams WHERE false"))
                rls_active, bypass = conn.execute(sa.text(rls.RLS_ROLES_SQL)).one()
        except Exception as exc:
            raise MemoryError(
                code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "schema_not_ready"}
            ) from exc
        # Fail closed when row-level security does not bind the runtime role (kill switch, BYPASSRLS).
        if (not rls_active or bypass) and os.environ.get("AM_RLS_OPTIONAL") != "1":
            raise MemoryError(
                code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "rls_inactive"}
            )
        if not os.environ.get("RAGFLOW_API_KEY"):
            # Memory-only: with no key `RagflowIndex.from_env` is the no-op index, so documents
            # answer RAGFLOW_UNCONFIGURED and tenancy is not needed.
            return {"status": "ready", "service": SERVICE_NAME, "mode": "memory_only"}
        # Documents live only in per-workspace tenants (ARCH-02). This is the `RagflowTenants.from_env`
        # None condition (key ring and salt), checked without building its admin HTTP client per probe.
        from agents_memory.memory.ragflow_tenants import SALT_ENV
        from agents_memory.memory.token_vault import TokenVault

        try:
            tenancy = TokenVault.from_env() is not None and bool(
                os.environ.get(SALT_ENV, "").strip()
            )
        except ValueError:  # an unparseable key ring
            tenancy = False
        if not tenancy:
            raise MemoryError(
                code=MemoryErrorCode.RAGFLOW_UNAVAILABLE,
                details={"reason": "tenancy_not_configured"},
            )
        return {"status": "ready", "service": SERVICE_NAME, "mode": "full"}

    from agents_memory.memory.web_api import create_tools_router

    from . import (
        a2a_web,
        app_routes_agent,
        app_routes_auth,
        app_routes_datasets,
        app_routes_invites,
        app_routes_keys,
        app_routes_teams,
    )

    # Factories are lambdas so monkeypatching app._db_engine / _memory_repo / _shared_index still works.
    engine = lambda: _db_engine()
    personal = live_principal.require_personal_identity
    login_failures = app_routes_auth.LoginThrottle()  # sign-in and key re-auth share one count
    modules = [
        app_routes_auth.create_router(personal_identity=personal, failures=login_failures),
        app_routes_keys.create_router(
            engine=engine, personal_identity=personal, failures=login_failures
        ),
        create_tools_router(live_principal.require_identity, lambda: _tools_server()),
        app_routes_teams.create_router(
            engine=engine, index=lambda: _shared_index(), personal_identity=personal
        ),
        app_routes_invites.create_router(engine=engine, personal_identity=personal),
        app_routes_datasets.create_router(
            engine=engine,
            index=lambda: _shared_index(),
            principal=live_principal.require_live_principal,
        ),
        app_routes_agent.create_router(
            engine=engine,
            repo=lambda: _memory_repo(),
            live_principal=live_principal.require_live_principal,
        ),
        a2a_web.create_router(live_principal.require_live_principal),
    ]
    v1 = APIRouter(prefix="/am/v1")
    for module in modules:
        v1.include_router(module)
    app.include_router(v1)
    _add_bearer_auth(app)

    return app


def _add_bearer_auth(app: FastAPI) -> None:
    """OpenAPI declares ``bearerAuth``; routes with credentials require it."""
    build = app.openapi

    def openapi() -> dict:
        if app.openapi_schema is None:
            spec = build()
            spec.setdefault("components", {})["securitySchemes"] = {
                "bearerAuth": {"type": "http", "scheme": "bearer"}
            }
            for item in spec.get("paths", {}).values():
                for op in item.values():
                    if op.get("x-am-credentials"):
                        op["security"] = [{"bearerAuth": []}]
        return app.openapi_schema

    app.openapi = openapi
