"""Live-membership bearer auth for every platform HTTP route.

One resolver for the whole platform. An ``sk_am_`` bearer goes through the
memory server's :class:`~extensions.memory.server.KeyResolver` on EVERY
request, so a team key whose member was removed stops working at once (404,
the same closed envelope as the MCP ``_guard``). An ``ams_`` bearer is a
native session (0014) checked in Postgres on every request, so a revoked
session or a disabled account is 401 at once. Any other bearer is a
Supabase JWT verified remotely by :mod:`.jwt_verify` (until P5-2).

* :func:`require_live_principal` admits personal and team keys (``/agent``,
  ``/prompt-templates*``, ``/a2a/*``).
* :func:`require_personal_identity` additionally rejects team keys with 403
  (``/tenant``, ``/keys*``, ``/provision-key``, ``/teams*``, ``/invites*``).

The presented key is never echoed into an error.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import sqlalchemy as sa
from fastapi import Depends, Header, HTTPException

from extensions.auth import apikey as sk_auth
from extensions.auth import principal as auth_principal
from extensions.memory import accounts
from extensions.memory.errors import MemoryError as MemoryDomainError
from extensions.memory.errors import MemoryErrorCode, MemoryStoreUnavailable
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import KeyResolver

from . import jwt_verify

logger = logging.getLogger("langchain_agent.live_principal")

_engine_factory: Callable[[], sa.Engine] | None = None


def configure(engine_factory: Callable[[], sa.Engine]) -> None:
    """Set the engine factory the resolver uses (called by ``create_app``)."""
    global _engine_factory
    _engine_factory = engine_factory


def engine() -> sa.Engine:
    """The configured memory-store engine (shared with the auth routes)."""
    if _engine_factory is None:
        raise RuntimeError("live_principal is not configured")
    return _engine_factory()


def _resolve_key(credential: str) -> sk_auth.Identity:
    return KeyResolver(MemoryRepo(engine=engine())).resolve(credential)


def _resolve_session(credential: str) -> tuple[auth_principal.Principal, dict]:
    try:
        with engine().connect() as conn:
            who = accounts.verify_session(conn, credential)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail="memory store not configured") from exc
    except sa.exc.SQLAlchemyError as exc:
        logger.error("session auth: memory store unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="memory store unavailable") from exc
    if who is None:
        raise HTTPException(status_code=401, detail="invalid or expired session")
    principal = auth_principal.principal_from_account(who["user_id"])
    return principal, {"sub": who["user_id"], "email": who["email"], "am_session": True}


def require_live_principal(
    authorization: str | None = Header(None, alias="Authorization"),
) -> tuple[auth_principal.Principal, dict]:
    """Bearer -> ``(Principal, claims)``, with a live membership check for team keys."""
    if not isinstance(authorization, str) or not authorization:
        raise HTTPException(status_code=401, detail="missing Authorization header")
    scheme, _, credential = authorization.partition(" ")
    credential = credential.strip()
    if scheme.lower() != "bearer" or not credential:
        raise HTTPException(status_code=401, detail="invalid Authorization header")

    if credential.startswith(sk_auth.DEFAULT_PREFIX):
        try:
            identity = _resolve_key(credential)
        except sk_auth.AuthError as exc:
            raise HTTPException(status_code=401, detail=f"invalid API key ({exc.reason})") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc
        except (MemoryStoreUnavailable, sa.exc.SQLAlchemyError) as exc:
            logger.error("api-key auth: memory store unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=500, detail="memory store unavailable") from exc
        except MemoryDomainError as exc:
            if exc.code is not MemoryErrorCode.NOT_FOUND:
                raise
            # A team key whose member was removed: the MCP guard's closed envelope.
            raise HTTPException(status_code=404, detail="no memory scope for this identity") from exc
        principal = auth_principal.principal_from_identity(identity)
        # sub is the accountable member (== tenant for personal keys).
        return principal, {"sub": identity.user, "am_api_key": True}

    if credential.startswith(accounts.SESSION_PREFIX):
        return _resolve_session(credential)

    try:
        # Called through the module so tests can monkeypatch jwt_verify.verify_token.
        claims = jwt_verify.verify_token(credential)
    except jwt_verify.AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return auth_principal.principal_from_claims(claims), claims


def require_personal_identity(
    auth: tuple[auth_principal.Principal, dict] = Depends(require_live_principal),
) -> tuple[auth_principal.Principal, dict]:
    """Like :func:`require_live_principal`, but team keys get 403 (management routes)."""
    principal, _claims = auth
    if principal.tenant_id != principal.user_id:
        raise HTTPException(
            status_code=403,
            detail="shared-scope API keys are not accepted here; use a personal key",
        )
    return auth
