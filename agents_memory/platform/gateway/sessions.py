"""Workspace sessions (Postgres, sealed credentials) and membership lookups against the platform."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from typing import Literal, TypedDict

import httpx
import sqlalchemy as sa
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn
from agents_memory.memory.db import create_engine
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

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
        plain = AESGCM(_seal_key(session_id)).decrypt(
            sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], aad
        )
    except InvalidTag as exc:
        raise ValueError("sealed credential does not open with this session id") from exc
    return plain.decode()


_COLUMNS = (
    "account_id",
    "account_label",
    "workspace_id",
    "workspace_name",
    "workspace_kind",
    "dataset_id",
    "credential_kind",
)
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

    def __init__(
        self, engine: sa.Engine, *, max_per_account: int = MAX_SESSIONS_PER_ACCOUNT
    ) -> None:
        self.engine = engine  # public: `TenantTokens` reads `ragflow_tenants` through the same pool
        self._cap = max_per_account

    @classmethod
    def from_env(cls) -> PgSessionStore | None:
        dsn = resolve_dsn(APP_DSN_ENV, required=False)
        return cls(create_engine(dsn, pool_pre_ping=True)) if dsn else None

    def put(self, session_id: str, session: WorkspaceSession, ttl_s: int = SESSION_TTL_S) -> None:
        params = {c: session[c] for c in _COLUMNS}
        params.update(
            session_hash=session_hash(session_id),
            sealed=seal(session_id, session["credential"]),
            ttl_s=ttl_s,
        )
        with self.engine.begin() as conn:
            conn.execute(_UPSERT, params)
            conn.execute(_CAP, {"account_id": session["account_id"], "cap": self._cap})

    def get(self, session_id: str) -> WorkspaceSession | None:
        key = {"session_hash": session_hash(session_id)}
        with self.engine.begin() as conn:
            conn.execute(
                sa.text(
                    "DELETE FROM gateway_sessions WHERE session_hash = :session_hash "
                    "AND expires_at <= now()"
                ),
                key,
            )
            row = conn.execute(_SELECT, key).mappings().first()
        if row is None:
            return None
        try:
            credential = unseal(session_id, bytes(row["sealed_credential"]))
        except ValueError:
            return None
        session = {c: row[c] for c in _COLUMNS}
        return WorkspaceSession(
            **session, credential=credential, expires_at=float(row["expires_at"])
        )

    def delete(self, session_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM gateway_sessions WHERE session_hash = :h"),
                {"h": session_hash(session_id)},
            )

    def sweep(self) -> int:
        with self.engine.begin() as conn:
            return conn.execute(
                sa.text("DELETE FROM gateway_sessions WHERE expires_at <= now()")
            ).rowcount

    def dispose(self) -> None:
        self.engine.dispose()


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


def credential_for(state, session_id: str, session: WorkspaceSession) -> str:
    """The session's credential: ``PgSessionStore.get`` already unsealed it; the platform checks it per call."""
    return session["credential"]


async def platform_json(
    state, method: str, path: str, credential: str, body: dict | None = None
) -> dict:
    """One platform ``/am/v1`` call with ``credential``; a 401 raises ``UNAUTHORIZED``."""
    try:
        response = await state.client.request(
            method,
            f"{state.platform}{path}",
            headers={"Authorization": f"Bearer {credential}"},
            json=body,
        )
    except httpx.RequestError as exc:  # a dead platform is 503, never a 500
        raise _store_down("platform_unreachable") from exc
    if response.status_code == 401:
        raise MemoryError(code=MemoryErrorCode.UNAUTHORIZED)
    if response.status_code == 429:
        raise MemoryError(code=MemoryErrorCode.RATE_LIMITED)
    if 400 <= response.status_code < 500:  # the platform's catalog code when it sent one
        try:
            code = MemoryErrorCode(response.json()["error"]["code"])
        except (ValueError, KeyError, TypeError):
            code = MemoryErrorCode.WORKSPACE_NOT_AVAILABLE
        raise MemoryError(code=code)
    if response.status_code != 200:
        raise _store_down("platform_check_failed")
    return response.json()


async def ends_session_on_401(state, session_id: str | None, call):
    """Await ``call``; with a session, a platform 401 deletes the row and answers ``NO_SESSION``."""
    try:
        return await call
    except MemoryError as exc:
        if session_id is None or exc.code is not MemoryErrorCode.UNAUTHORIZED:
            raise
        await store_call(state, "delete", session_id)
        raise MemoryError(code=MemoryErrorCode.NO_SESSION) from exc


async def end_session(state, session_id: str, session: WorkspaceSession | None) -> None:
    """Delete the row and, for a sign-in session, revoke its ``ams_`` token on the platform too."""
    await store_call(state, "delete", session_id)
    if not session or session["credential_kind"] != "session":
        return
    try:
        revoked = await state.client.delete(
            f"{state.platform}/am/v1/auth/session",
            headers={"Authorization": f"Bearer {session['credential']}"},
        )
        if revoked.status_code not in {204, 401}:
            logger.warning("platform session revoke answered %s", revoked.status_code)
    except httpx.HTTPError as exc:  # the cookie is cleared regardless
        logger.warning("platform session revoke failed (%s)", type(exc).__name__)


async def workspace_directory(state, credential: str) -> dict:
    """Live ``GET /am/v1/workspaces``; concurrent calls for one credential share a single request.

    No result is reused after it completes, so the first request after a removal
    is denied even when a page has just loaded.
    """
    inflight = state.workspace_directory_inflight
    key = hashlib.sha256(credential.encode("utf-8")).hexdigest()
    task = inflight.get(key)
    if task is None:
        task = asyncio.ensure_future(platform_json(state, "GET", "/am/v1/workspaces", credential))
        inflight[key] = task
        task.add_done_callback(
            lambda done: inflight.pop(key, None) if inflight.get(key) is done else None
        )
    # shield: one cancelled waiter (client disconnect) must not cancel the shared lookup.
    return await asyncio.shield(task)


def find_workspace(directory: dict, workspace_id: str | None) -> dict | None:
    """The directory entry for ``workspace_id``; ``None`` selects the personal workspace."""
    return next(
        (
            item
            for item in directory.get("workspaces", [])
            if (
                item.get("workspace_id") == workspace_id
                if workspace_id
                else item.get("kind") == "personal"
            )
        ),
        None,
    )


async def session_from_cookie(state, request: Request) -> WorkspaceSession | None:
    require_store(state)
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    return await store_call(state, "get", session_id) if session_id else None


async def current_workspace_session(state, request: Request) -> dict:
    """The cookie's session, checked against a live directory; guards every scoped RAGFlow call."""
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    session = await session_from_cookie(state, request)
    if not session:
        raise MemoryError(code=MemoryErrorCode.NO_SESSION)
    if (
        session["dataset_id"] is None
    ):  # signed in, no workspace entered yet: nothing to scope RAGFlow to
        raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
    directory = await ends_session_on_401(
        state, session_id, workspace_directory(state, credential_for(state, session_id, session))
    )
    workspace = find_workspace(directory, session["workspace_id"])
    if not workspace:
        await store_call(state, "delete", session_id)
        raise MemoryError(code=MemoryErrorCode.OUTSIDE_WORKSPACE)
    return {
        **session,
        "dataset_id": workspace.get(
            "dataset_id"
        ),  # the live binding: a rebind never drops the session
        "workspace_name": workspace.get("name") or session["workspace_id"],
        "directory": directory,
    }
