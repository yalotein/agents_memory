"""Live-membership bearer auth for every platform HTTP route.

One resolver for the whole platform. An ``sk_am_`` bearer goes through the
memory server's :class:`~agents_memory.memory.server.KeyResolver` on EVERY
request, so a team key whose member was removed stops working at once
(``WORKSPACE_NOT_AVAILABLE``, the same closed envelope as the MCP ``_guard``). An ``ams_`` bearer is a
native session (0014) checked in Postgres on every request, so a revoked
session or a disabled account is 401 at once. Any other bearer is 401
``UNAUTHORIZED`` with no network call.

* :func:`require_live_principal` admits personal and team keys (``/agent``,
  ``/prompt-templates*``, ``/a2a/*``).
* :func:`require_personal_identity` additionally rejects team (pinned) keys with
  ``PINNED_KEY_NOT_ALLOWED`` (``/am/v1/keys*``, ``/tenant``, ``/provision-key``, ``/teams*``, ``/invites*``).
* :func:`require_identity` is the live principal as a memory-server ``Identity``
  (the ``/am/v1/tools`` RPC and ``/am/v1/workspaces``); a native session is personal.
* :func:`resolve_workspace_for` applies a ``workspace_id`` selector to that identity
  (``/am/v1/agent/messages``).

The presented key is never echoed into an error.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Literal

import sqlalchemy as sa
from fastapi import Depends, Header, Request

from agents_memory.auth import apikey as sk_auth
from agents_memory.auth import principal as auth_principal
from agents_memory.memory import accounts, rls
from agents_memory.memory.errors import MemoryError as MemoryDomainError
from agents_memory.memory.errors import MemoryErrorCode
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.server import KeyResolver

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


def _unauthorized(reason: str) -> MemoryDomainError:
    return MemoryDomainError(code=MemoryErrorCode.UNAUTHORIZED, details={"reason": reason})


def _resolve_session(credential: str) -> tuple[auth_principal.Principal, dict]:
    # A dead or unset store propagates (STORE_UNAVAILABLE via the error handlers).
    with rls.connect(
        engine(), tenant=None, user=None
    ) as conn:  # accounts and auth_tokens are RLS-exempt
        who = accounts.verify_session(conn, credential)
    if who is None:
        raise _unauthorized("session")
    principal = auth_principal.principal_from_account(who["user_id"])
    return principal, {
        "sub": who["user_id"],
        "email": who["email"],
        "language": who["language"],
        "am_session": True,
    }


def require_live_principal(
    authorization: str | None = Header(None, alias="Authorization"),
    request: Request = None,
) -> tuple[auth_principal.Principal, dict]:
    """Bearer -> ``(Principal, claims)``, with a live membership check for team keys.

    On success it sets ``request.state.authenticated``: the rate limiter charges the client
    address for any bearer that did not authenticate."""
    auth = _live_principal(authorization)
    if request is not None:
        request.state.authenticated = True
    return auth


def _live_principal(authorization: str | None) -> tuple[auth_principal.Principal, dict]:
    if not isinstance(authorization, str) or not authorization:
        raise _unauthorized("missing")
    scheme, _, credential = authorization.partition(" ")
    credential = credential.strip()
    if scheme.lower() != "bearer" or not credential:
        raise _unauthorized("malformed")

    if credential.startswith(sk_auth.DEFAULT_PREFIX):
        # AuthError -> UNAUTHORIZED; a removed team member -> WORKSPACE_NOT_AVAILABLE
        # (the MCP guard's closed envelope); a dead store -> STORE_UNAVAILABLE.
        identity = _resolve_key(credential)
        principal = auth_principal.principal_from_identity(identity)
        # sub is the accountable member (== tenant for personal keys).
        return principal, {"sub": identity.user, "am_api_key": True}

    if credential.startswith(accounts.SESSION_PREFIX):
        return _resolve_session(credential)

    raise _unauthorized("credential_kind")


def require_personal_identity(
    auth: tuple[auth_principal.Principal, dict] = Depends(require_live_principal),
) -> tuple[auth_principal.Principal, dict]:
    """Like :func:`require_live_principal`, but team keys get 403 (management routes)."""
    principal, _claims = auth
    if principal.tenant_id != principal.user_id:
        raise MemoryDomainError(code=MemoryErrorCode.PINNED_KEY_NOT_ALLOWED)
    return auth


def key_kind(auth: tuple[auth_principal.Principal, dict]) -> Literal["personal", "pinned"] | None:
    """``personal`` or ``pinned`` for an ``sk_am_`` key; ``None`` for a session."""
    principal, claims = auth
    if not claims.get("am_api_key"):
        return None
    return "pinned" if principal.tenant_id != principal.user_id else "personal"


def require_identity(
    auth: tuple[auth_principal.Principal, dict] = Depends(require_live_principal),
) -> sk_auth.Identity:
    """The live principal as the ``Identity`` the memory tools act as."""
    principal, _claims = auth
    return sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)


def resolve_workspace_for(identity: sk_auth.Identity, workspace_id: str | None) -> sk_auth.Identity:
    """Select ``workspace_id`` for ``identity``: a personal key may pick a team it is a live
    member of (else ``WORKSPACE_NOT_AVAILABLE``); a pinned key stays in its team
    (``PINNED_KEY_NOT_ALLOWED``). No selector keeps the credential's own workspace."""
    if not workspace_id:
        return identity
    return KeyResolver(MemoryRepo(engine=engine())).resolve_workspace(identity, workspace_id)
