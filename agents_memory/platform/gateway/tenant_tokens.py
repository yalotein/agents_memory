"""Per-request workspace route: native (the workspace's own RAGFlow token) or preparing (no upstream call).

One primary-key read of ``ragflow_tenants`` per request in the account's checked RLS context (a non-member
is refused by the database as well as by the platform lookup), never cached, so a status flip is seen by the
next request. Only decrypted tokens are cached, keyed by a digest of the sealed value. Tokens are never logged.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Literal

import sqlalchemy as sa
from starlette.concurrency import run_in_threadpool

from agents_memory.memory import rls
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.token_vault import TokenVault

logger = logging.getLogger(__name__)
_CACHE_MAX = 1024
_SELECT = sa.text(
    "SELECT status, token_sealed FROM agents_memory.ragflow_tenants WHERE scope_id = :s"
)


@dataclass(frozen=True)
class WorkspaceRoute:
    mode: Literal["native", "preparing"]
    token: str | None = None

    def __repr__(self) -> str:  # never print the token
        return f"WorkspaceRoute(mode={self.mode!r})"


PREPARING = WorkspaceRoute("preparing")


class TenantTokens:
    def __init__(self, engine: sa.Engine, vault: TokenVault | None) -> None:
        self._engine = engine
        self._vault = vault
        self._tokens: dict[str, str] = {}

    def _row(self, workspace_id: str, account_id: str):
        with rls.connect(self._engine, tenant=workspace_id, user=account_id) as conn:
            return conn.execute(_SELECT, {"s": workspace_id}).one_or_none()

    def _open(self, workspace_id: str, sealed: str) -> str:
        # The scope id is the AAD, so it is part of the cache key: a sealed value copied to another row never opens.
        key = hashlib.sha256(f"{workspace_id}\0{sealed}".encode()).hexdigest()
        token = self._tokens.get(key)
        if token is None:
            token = self._vault.open(workspace_id, sealed)
            if len(self._tokens) >= _CACHE_MAX:
                self._tokens.pop(next(iter(self._tokens)))
            self._tokens[key] = token
        return token

    async def route_for(self, workspace_id: str, account_id: str) -> WorkspaceRoute:
        """Only an ``active`` tenant is served; every other status (legacy and rolled back included) is preparing."""
        try:
            row = await run_in_threadpool(self._row, workspace_id, account_id)
        except sa.exc.DBAPIError as exc:  # the type only: the message can carry the DSN
            logger.error("gateway tenant lookup failed (%s)", type(exc.orig).__name__)
            raise MemoryError(
                code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "tenant_lookup_failed"}
            ) from exc
        status, sealed = row if row else (None, None)
        if status != "active":
            return PREPARING
        # Fail closed: an active scope with no readable token is never served.
        if self._vault is None or not sealed:
            reason = "token_keys_missing" if self._vault is None else "token_missing"
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": reason})
        try:
            return WorkspaceRoute("native", self._open(workspace_id, sealed))
        except ValueError as exc:
            raise MemoryError(
                code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": "token_unreadable"}
            ) from exc
