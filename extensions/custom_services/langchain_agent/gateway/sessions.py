"""Workspace sessions and membership lookups against the agents-memory platform."""

from __future__ import annotations

import asyncio
import hashlib
import time

from fastapi import HTTPException, Request

WORKSPACE_COOKIE = "am_workspace_session"
WORKSPACE_SESSION_TTL = 8 * 60 * 60


class InMemorySessionStore:
    """Opaque browser cookie -> server-side credentials, process-local, lost on restart.

    Session dict keys: api_key, workspace_id, workspace_name, dataset_id, account_id, expires_at.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, dict] = {}

    def get(self, session_id: str) -> dict | None:
        return self._sessions.get(session_id)

    def put(self, session_id: str, session: dict) -> None:
        self.sweep()
        self._sessions[session_id] = session

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def sweep(self) -> int:
        now = time.time()
        expired = [key for key, session in self._sessions.items() if session["expires_at"] <= now]
        for key in expired:
            del self._sessions[key]
        return len(expired)


async def call_memory_tool(state, name: str, api_key: str, arguments: dict):
    response = await state.client.post(
        f"{state.platform}/memory/tools/{name}",
        headers={"Authorization": f"Bearer {api_key}"},
        json=arguments,
    )
    if response.status_code == 429:
        raise HTTPException(status_code=429, detail="Workspace authorization is rate limited; retry shortly")
    if response.status_code >= 500:
        raise HTTPException(status_code=503, detail="Workspace authorization service is unavailable")
    if response.status_code == 401:
        raise HTTPException(status_code=401, detail="The agents-memory key is invalid or expired")
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not verify the selected workspace")
    payload = response.json()
    if payload.get("error"):
        raise HTTPException(status_code=403, detail="The selected workspace is not accessible")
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
        task = asyncio.ensure_future(call_memory_tool(state, "list_accessible_workspaces", api_key, {}))
        inflight[key] = task
        task.add_done_callback(lambda done: inflight.pop(key, None) if inflight.get(key) is done else None)
    # shield: one cancelled waiter (client disconnect) must not cancel the shared lookup.
    return await asyncio.shield(task)


async def account_id_for_key(state, api_key: str) -> str:
    response = await state.client.get(
        f"{state.platform}/tenant", headers={"Authorization": f"Bearer {api_key}"}
    )
    if response.status_code == 401:
        raise HTTPException(status_code=401, detail="The agents-memory key is invalid or expired")
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify the agents-memory account")
    payload = response.json()
    account_id = payload.get("tenant_id") or payload.get("sub")
    if not isinstance(account_id, str) or not account_id:
        raise HTTPException(status_code=503, detail="The agents-memory account response is incomplete")
    return account_id


async def session_from_cookie(state, request: Request):
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    session = state.sessions.get(session_id)
    if not session or session["expires_at"] <= time.time():
        state.sessions.delete(session_id)
        return None
    return session


async def current_workspace_session(state, request: Request) -> dict:
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    session = state.sessions.get(session_id)
    if not session or session["expires_at"] <= time.time():
        state.sessions.delete(session_id)
        raise HTTPException(status_code=401, detail="Choose a workspace from agents-memory to continue")
    directory = await workspace_directory(state, session["api_key"])
    workspace = next(
        (item for item in directory.get("workspaces", []) if item.get("workspace_id") == session["workspace_id"]),
        None,
    )
    if not workspace or workspace.get("dataset_id") != session["dataset_id"]:
        state.sessions.delete(session_id)
        raise HTTPException(status_code=403, detail="Workspace membership or dataset binding changed")
    return {
        **session,
        "workspace_name": workspace.get("name") or session["workspace_id"],
        "directory": directory,
    }
