"""Per-request workspace route: native (the workspace's own RAGFlow token), legacy (service key) or preparing.

One primary-key read of ``ragflow_tenants`` per request, never cached, so a status flip is seen by the
next request. Only decrypted tokens are cached, keyed by a digest of the sealed value. Tokens are never logged.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Literal

import sqlalchemy as sa
from starlette.concurrency import run_in_threadpool

from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.token_vault import TokenVault

logger = logging.getLogger(__name__)
_CACHE_MAX = 1024
_SELECT = sa.text("SELECT status, token_sealed FROM agents_memory.ragflow_tenants WHERE scope_id = :s")
_READS = frozenset({"GET", "HEAD"})


@dataclass(frozen=True)
class WorkspaceRoute:
    mode: Literal["native", "legacy", "preparing"]
    token: str | None = None

    def __repr__(self) -> str:  # never print the token
        return f"WorkspaceRoute(mode={self.mode!r})"


LEGACY = WorkspaceRoute("legacy")
PREPARING = WorkspaceRoute("preparing")


def _mode(status: str | None, dataset_id: str | None, method: str) -> str:
    if status == "active":
        return "native"
    if status in ("retiring", "retired") or not dataset_id:
        return "preparing"
    if status == "migrating":  # write freeze: reads stay on the shared tenant until cutover
        return "legacy" if method in _READS else "preparing"
    return "legacy"


class TenantTokens:
    def __init__(self, engine: sa.Engine, vault: TokenVault | None) -> None:
        self._engine = engine
        self._vault = vault
        self._tokens: dict[str, str] = {}

    def _row(self, workspace_id: str):
        with self._engine.connect() as conn:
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

    async def route_for(self, workspace_id: str, *, dataset_id: str | None, method: str) -> WorkspaceRoute:
        try:
            row = await run_in_threadpool(self._row, workspace_id)
        except sa.exc.DBAPIError as exc:  # the type only: the message can carry the DSN
            logger.error("gateway tenant lookup failed (%s)", type(exc.orig).__name__)
            raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "tenant_lookup_failed"}) from exc
        status, sealed = row if row else (None, None)
        mode = _mode(status, dataset_id, method)
        if mode != "native":
            return LEGACY if mode == "legacy" else PREPARING
        # Fail closed: an active scope never falls back to the service key.
        if self._vault is None or not sealed:
            reason = "token_keys_missing" if self._vault is None else "token_missing"
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": reason})
        try:
            return WorkspaceRoute("native", self._open(workspace_id, sealed))
        except ValueError as exc:
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": "token_unreadable"}) from exc
