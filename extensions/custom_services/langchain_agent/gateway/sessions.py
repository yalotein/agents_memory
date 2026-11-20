"""Workspace sessions (Postgres, sealed credentials) and membership lookups against the platform."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from typing import Literal, TypedDict

import sqlalchemy as sa
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.db import create_engine
from extensions.memory.errors import MemoryError, MemoryErrorCode

logger = logging.getLogger(__name__)

WORKSPACE_COOKIE = "am_workspace_session"
SESSION_TTL_S = 8 * 60 * 60
MAX_SESSIONS_PER_ACCOUNT = 5
_SEAL_INFO = b"agents-memory gateway session v1"
_NONCE_BYTES = 12


class WorkspaceSession(TypedDict):
    """One browser session. ``credential`` is plaintext in process only; it is stored sealed."""

    account_id: str
    account_label: str
    workspace_id: str
    workspace_name: str
    workspace_kind: Literal["personal", "team"]
    dataset_id: str | None
    credential_kind: Literal["personal_key", "session"]
    credential: str
    expires_at: float


def session_hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode()).hexdigest()


def _seal_key(session_id: str) -> bytes:
    # Derived from the cookie itself: the table alone never yields a credential.
    return HKDF(hashes.SHA256(), 32, salt=None, info=_SEAL_INFO).derive(session_id.encode())


def seal(session_id: str, plaintext: str) -> bytes:
    nonce = os.urandom(_NONCE_BYTES)
    aad = session_hash(session_id).encode()
    return nonce + AESGCM(_seal_key(session_id)).encrypt(nonce, plaintext.encode(), aad)


def unseal(session_id: str, sealed: bytes) -> str:
    """The plaintext; ``ValueError`` on a wrong session id or a tampered value."""
    aad = session_hash(session_id).encode()
    try:
        plain = AESGCM(_seal_key(session_id)).decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], aad)
    except InvalidTag as exc:
        raise ValueError("sealed credential does not open with this session id") from exc
    return plain.decode()


_COLUMNS = ("account_id", "account_label", "workspace_id", "workspace_name", "workspace_kind",
            "dataset_id", "credential_kind")
_UPSERT = sa.text(f"""
    INSERT INTO gateway_sessions (session_hash, {", ".join(_COLUMNS)}, sealed_credential, expires_at)
    VALUES (:session_hash, {", ".join(":" + c for c in _COLUMNS)}, :sealed,
            now() + make_interval(secs => :ttl_s))
    ON CONFLICT (session_hash) DO UPDATE SET
        {", ".join(f"{c} = EXCLUDED.{c}" for c in _COLUMNS)},
        sealed_credential = EXCLUDED.sealed_credential, expires_at = EXCLUDED.expires_at
""")
_CAP = sa.text("""
    DELETE FROM gateway_sessions WHERE account_id = :account_id AND session_hash NOT IN (
        SELECT session_hash FROM gateway_sessions WHERE account_id = :account_id
        ORDER BY created_at DESC LIMIT :cap)
""")
_SELECT = sa.text(f"""
    SELECT {", ".join(_COLUMNS)}, sealed_credential, extract(epoch FROM expires_at) AS expires_at
    FROM gateway_sessions WHERE session_hash = :session_hash
""")


class PgSessionStore:
    """Opaque browser cookie -> session row in ``agents_memory.gateway_sessions``; survives restarts."""

    def __init__(self, engine: sa.Engine, *, max_per_account: int = MAX_SESSIONS_PER_ACCOUNT) -> None:
        self._engine = engine
        self._cap = max_per_account

    @classmethod
    def from_env(cls) -> PgSessionStore | None:
        dsn = resolve_dsn(APP_DSN_ENV, required=False)
        return cls(create_engine(dsn, pool_pre_ping=True)) if dsn else None

    def put(self, session_id: str, session: WorkspaceSession, ttl_s: int = SESSION_TTL_S) -> None:
        params = {c: session[c] for c in _COLUMNS}
        params.update(session_hash=session_hash(session_id), sealed=seal(session_id, session["credential"]),
                      ttl_s=ttl_s)
        with self._engine.begin() as conn:
            conn.execute(_UPSERT, params)
            conn.execute(_CAP, {"account_id": session["account_id"], "cap": self._cap})

    def get(self, session_id: str) -> WorkspaceSession | None:
        key = {"session_hash": session_hash(session_id)}
        with self._engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM gateway_sessions WHERE session_hash = :session_hash "
                                 "AND expires_at <= now()"), key)
            row = conn.execute(_SELECT, key).mappings().first()
        if row is None:
            return None
        try:
            credential = unseal(session_id, bytes(row["sealed_credential"]))
        except ValueError:
            return None
        session = {c: row[c] for c in _COLUMNS}
        return WorkspaceSession(**session, credential=credential, expires_at=float(row["expires_at"]))

    def delete(self, session_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM gateway_sessions WHERE session_hash = :h"),
                         {"h": session_hash(session_id)})

    def sweep(self) -> int:
        with self._engine.begin() as conn:
            return conn.execute(sa.text("DELETE FROM gateway_sessions WHERE expires_at <= now()")).rowcount

    def dispose(self) -> None:
        self._engine.dispose()


async def sweep_loop(store: PgSessionStore, interval_s: float = 300.0) -> None:
    while True:
        await asyncio.sleep(interval_s)
        try:
            await run_in_threadpool(store.sweep)
        except Exception:  # the next round retries; one bad round must not end the loop
            logger.exception("gateway session sweep failed")


def _store_down(reason: str) -> MemoryError:
    return MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": reason})


def require_store(state) -> PgSessionStore:
    """The session store, or 503: without Postgres the gateway refuses every session."""
    if state.sessions is None:
        raise _store_down("session_store_not_configured")
    return state.sessions


async def store_call(state, method: str, *args):
    """Run one blocking store call off the event loop; a database failure is a 503."""
    store = require_store(state)
    try:
        return await run_in_threadpool(getattr(store, method), *args)
    except sa.exc.DBAPIError as exc:
        # The type only: the message can carry the DSN or SQL.
        logger.error("gateway session store %s failed (%s)", method, type(exc.orig).__name__)
        raise _store_down("session_store_failed") from exc


async def call_memory_tool(state, name: str, api_key: str, arguments: dict):
    response = await state.client.post(
        f"{state.platform}/memory/tools/{name}",
        headers={"Authorization": f"Bearer {api_key}"},
        json=arguments,
    )
    if response.status_code == 429:
        raise MemoryError(code=MemoryErrorCode.RATE_LIMITED)
    if response.status_code >= 500:
        raise MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE)
    if response.status_code == 401:
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED)
    if response.status_code != 200:
        raise _store_down("workspace_check_failed")
    payload = response.json()
    if payload.get("error"):
        raise MemoryError(code=MemoryErrorCode.WORKSPACE_NOT_AVAILABLE)
    return payload


async def accessible_workspace(state, api_key: str, workspace_id: str):
    directory = await workspace_directory(state, api_key)
    return next(
        (item for item in directory.get("workspaces", []) if item.get("workspace_id") == workspace_id),
        None,
    )


async def workspace_directory(state, api_key: str) -> dict:
    """Live membership lookup; concurrent calls for one key share a single in-flight request.

    No result is reused after it completes, so the first request after a removal
    is denied even when a page has just loaded.
    """
    inflight = state.workspace_directory_inflight
    key = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    task = inflight.get(key)
    if task is None:
        task = asyncio.ensure_future(call_memory_tool(state, "list_workspaces", api_key, {}))
        inflight[key] = task
        task.add_done_callback(lambda done: inflight.pop(key, None) if inflight.get(key) is done else None)
    # shield: one cancelled waiter (client disconnect) must not cancel the shared lookup.
    return await asyncio.shield(task)


async def account_for_key(state, api_key: str) -> tuple[str, str]:
    """``(account_id, account_label)``; the label is the email, else the account id."""
    response = await state.client.get(
        f"{state.platform}/tenant", headers={"Authorization": f"Bearer {api_key}"}
    )
    if response.status_code == 401:
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED)
    if response.status_code != 200:
        raise _store_down("account_check_failed")
    payload = response.json()
    account_id = payload.get("tenant_id") or payload.get("sub")
    if not isinstance(account_id, str) or not account_id:
        raise _store_down("account_check_failed")
    email = payload.get("email")
    return account_id, email if isinstance(email, str) and email else account_id


async def session_from_cookie(state, request: Request) -> WorkspaceSession | None:
    require_store(state)
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    return await store_call(state, "get", session_id) if session_id else None


async def current_workspace_session(state, request: Request) -> dict:
    session = await session_from_cookie(state, request)
    if not session:
        raise MemoryError(code=MemoryErrorCode.NO_SESSION)
    directory = await workspace_directory(state, session["credential"])
    workspace = next(
        (item for item in directory.get("workspaces", []) if item.get("workspace_id") == session["workspace_id"]),
        None,
    )
    if not workspace or workspace.get("dataset_id") != session["dataset_id"]:
        await store_call(state, "delete", request.cookies.get(WORKSPACE_COOKIE, ""))
        raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
    return {
        **session,
        "workspace_name": workspace.get("name") or session["workspace_id"],
        "directory": directory,
    }
