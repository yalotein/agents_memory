"""Authenticated, server-mediated A2A calls exposed to the Workbench UI.

Peer URLs and credentials are operator configuration. The browser can select
only an allowlisted peer/action and never receives the peer API key.
"""

from __future__ import annotations

import dataclasses
import ipaddress
import json
import os
from collections.abc import Mapping
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from agents_memory.auth import apikey as sk_auth
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

from .auth import live_principal as live

MAX_PARAMS_BYTES = 16 * 1024
MAX_PEER_BODY_BYTES = 262_144
PEER_TIMEOUT_SECONDS = 15


class _PeerBodyTooLarge(Exception):
    pass


def _bad_peer_config() -> MemoryError:
    reason = {"reason": "peer_config_invalid"}
    return MemoryError(code=MemoryErrorCode.PEER_UNAVAILABLE, details=reason)


class A2ACallRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=80)
    params: dict = Field(default_factory=dict)
    workspace_id: str | None = Field(default=None, min_length=1, max_length=128)


BOTH: dict = {"x-am-credentials": ["personal", "pinned"]}
# 0.1 ``error_code`` of a failed peer call -> the v1 catalog code (real HTTP status).
PEER_CODES = {
    "peer_unavailable": MemoryErrorCode.PEER_UNAVAILABLE,
    "peer_auth_denied": MemoryErrorCode.PEER_ACL_DENIED,
    "peer_acl_denied": MemoryErrorCode.PEER_ACL_DENIED,
    "trace_mismatch": MemoryErrorCode.PEER_TRACE_MISMATCH,
    "peer_call_failed": MemoryErrorCode.PEER_CALL_FAILED,
}


def _valid_base_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    if parsed.scheme == "https":
        return value.rstrip("/")
    if parsed.scheme != "http":
        return None
    host = parsed.hostname.lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    return value.rstrip("/") if loopback else None


def _load_peers() -> list[dict]:
    raw = os.environ.get("A2A_WEB_PEERS_JSON", "")
    if not raw:
        return []
    try:
        peers = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise _bad_peer_config() from exc
    if not isinstance(peers, list) or len(peers) > 32:
        raise _bad_peer_config()
    result = []
    seen = set()
    for peer in peers:
        if not isinstance(peer, dict):
            raise _bad_peer_config()
        peer_id = peer.get("id")
        name = peer.get("name")
        base_url = _valid_base_url(peer.get("base_url"))
        agent_id = peer.get("agent_id")
        api_key = peer.get("api_key")
        actions = peer.get("allowed_actions")
        tenants = peer.get("allowed_tenants", [])
        users = peer.get("allowed_users", [])
        targets = peer.get("allowed_targets", [])
        if (
            not isinstance(peer_id, str)
            or not peer_id
            or len(peer_id) > 80
            or peer_id in seen
            or not isinstance(name, str)
            or not name
            or not base_url
            or not isinstance(agent_id, str)
            or not agent_id
            or not isinstance(api_key, str)
            or not api_key
            or not isinstance(actions, list)
            or not actions
            or any(not isinstance(action, str) or not action for action in actions)
            or not isinstance(tenants, list)
            or not isinstance(users, list)
            or not tenants
            and not users
            or not isinstance(targets, list)
            or any(not isinstance(item, str) or not item for item in [*tenants, *users, *targets])
        ):
            raise _bad_peer_config()
        seen.add(peer_id)
        result.append(
            {
                "id": peer_id,
                "name": name,
                "base_url": base_url,
                "agent_id": agent_id,
                "api_key": api_key,
                "allowed_actions": list(dict.fromkeys(actions)),
                "allowed_tenants": tenants,
                "allowed_users": users,
                "allowed_targets": targets,
            }
        )
    return result


def _peer_for_principal(peer_id: str, principal) -> dict:
    peer = next((row for row in _load_peers() if row["id"] == peer_id), None)
    if peer is None:
        raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "peer"})
    if (
        principal.tenant_id not in peer["allowed_tenants"]
        and principal.user_id not in peer["allowed_users"]
    ):
        raise MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "peer"})
    return peer


def _in_workspace(principal, workspace_id: str | None):
    """The principal acting in ``workspace_id`` (live membership; pinned keys stay put)."""
    identity = sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)
    identity = live.resolve_workspace_for(identity, workspace_id)
    return dataclasses.replace(principal, tenant_id=identity.tenant)


def nested_allowed(peer: Mapping, action: str, params: Mapping) -> bool:
    """An ``ask_peer`` call may relay only an allowed, non-relay action to an allowed target."""
    if action != "ask_peer":
        return True
    nested = params.get("action")
    return (
        nested in peer["allowed_actions"]
        and nested != "ask_peer"
        and params.get("target") in peer.get("allowed_targets", [])
    )


async def _peer_request(method: str, url: str, **kwargs) -> tuple[httpx.Response, bytes]:
    """One peer request whose body is read up to :data:`MAX_PEER_BODY_BYTES` (else raises)."""
    async with (
        httpx.AsyncClient(timeout=PEER_TIMEOUT_SECONDS, follow_redirects=False) as client,
        client.stream(method, url, **kwargs) as response,
    ):
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_PEER_BODY_BYTES:
                raise _PeerBodyTooLarge
        return response, bytes(body)


def _public_peer(peer: dict) -> dict:
    return {"id": peer["id"], "name": peer["name"], "allowed_actions": peer["allowed_actions"]}


async def peer_call(peer_id: str, action: str, params: dict, principal) -> dict:
    """Call an allowlisted peer action; a peer failure is the 0.1 ``status: "failed"`` body.

    Local refusals (unknown peer, action not allowed, oversized params) raise.
    """
    peer = _peer_for_principal(peer_id, principal)
    if action not in peer["allowed_actions"] or not nested_allowed(peer, action, params):
        raise MemoryError(code=MemoryErrorCode.PEER_ACL_DENIED)
    if len(json.dumps(params, ensure_ascii=False).encode("utf-8")) > MAX_PARAMS_BYTES:
        limit = {"limit_bytes": MAX_PARAMS_BYTES}
        raise MemoryError(code=MemoryErrorCode.PAYLOAD_TOO_LARGE, details=limit)

    request_id = str(uuid4())
    trace_id = str(uuid4())
    caller_id = os.environ.get("A2A_WEB_CALLER_ID", "agent_web")
    headers = {
        "X-Agent-API-Key": peer["api_key"],
        "X-Request-ID": request_id,
        "X-Caller-Agent": caller_id,
        "X-Trace-ID": trace_id,
    }
    payload = {
        "agent_type": peer["agent_id"],
        "action": action,
        "params": params,
        "request_id": request_id,
    }
    try:
        response, raw = await _peer_request(
            "POST", f"{peer['base_url']}/a2a/call", json=payload, headers=headers
        )
        is_json = response.headers.get("content-type", "").startswith("application/json")
        peer_body = json.loads(raw) if is_json else {}
    except _PeerBodyTooLarge:
        return {
            "status": "failed",
            "error_code": "peer_call_failed",
            "error": "A2A peer response is too large",
            "reason": "response_too_large",
            "peer_id": peer["id"],
            "action": action,
            "request_id": request_id,
            "trace_id": trace_id,
            "call_chain": [{"caller": caller_id, "peer": peer["agent_id"], "action": action}],
        }
    except (httpx.HTTPError, ValueError):
        return {
            "status": "failed",
            "error_code": "peer_unavailable",
            "error": "A2A peer could not be reached",
            "peer_id": peer["id"],
            "action": action,
            "request_id": request_id,
            "trace_id": trace_id,
            "call_chain": [{"caller": caller_id, "peer": peer["agent_id"], "action": action}],
        }

    if response.status_code in {401, 403}:
        return {
            "status": "failed",
            "error_code": "peer_auth_denied" if response.status_code == 401 else "peer_acl_denied",
            "error": "A2A peer rejected the configured caller credentials or permission",
            "peer_http_status": response.status_code,
            "peer_id": peer["id"],
            "action": action,
            "request_id": request_id,
            "trace_id": trace_id,
            "call_chain": [{"caller": caller_id, "peer": peer["agent_id"], "action": action}],
        }
    peer_trace_id = peer_body.get("trace_id") if isinstance(peer_body, dict) else None
    peer_request_id = peer_body.get("request_id") if isinstance(peer_body, dict) else None
    trace_matches = peer_trace_id == trace_id and peer_request_id == request_id
    peer_ok = (
        response.is_success
        and isinstance(peer_body, dict)
        and peer_body.get("status") == "success"
        and trace_matches
    )
    return {
        "status": "success" if peer_ok else "failed",
        "error_code": None
        if peer_ok
        else (
            "trace_mismatch" if response.is_success and not trace_matches else "peer_call_failed"
        ),
        "error": None
        if peer_ok
        else (
            "A2A trace correlation failed"
            if response.is_success and not trace_matches
            else "A2A peer call failed"
        ),
        "peer_http_status": response.status_code,
        "peer_id": peer["id"],
        "peer_agent_id": peer["agent_id"],
        "action": action,
        "request_id": request_id,
        "trace_id": trace_id,
        "peer_trace_id": peer_trace_id,
        "peer_request_id": peer_request_id,
        "trace_matches": trace_matches,
        "call_chain": [
            {
                "caller": caller_id,
                "peer": peer["agent_id"],
                "action": action,
                "request_id": request_id,
                "trace_id": trace_id,
            }
        ],
        "result": peer_body.get("data") if peer_ok else None,
    }


def create_router(principal) -> APIRouter:
    router = APIRouter()

    @router.get("/a2a/peers", openapi_extra=BOTH)
    def list_peers(auth=Depends(principal), workspace_id: str | None = None) -> dict:
        principal = _in_workspace(auth[0], workspace_id)
        peers = [
            _public_peer(peer)
            for peer in _load_peers()
            if principal.tenant_id in peer["allowed_tenants"]
            or principal.user_id in peer["allowed_users"]
        ]
        return {"peers": peers}

    @router.get("/a2a/peers/{peer_id}/skills", openapi_extra=BOTH)
    async def list_peer_skills(
        peer_id: str, auth=Depends(principal), workspace_id: str | None = None
    ) -> dict:
        peer = _peer_for_principal(peer_id, _in_workspace(auth[0], workspace_id))
        try:
            response, raw = await _peer_request("GET", f"{peer['base_url']}/a2a/skills")
            response.raise_for_status()
            payload = json.loads(raw)
            skills = payload.get("skills") if isinstance(payload, dict) else None
            if not isinstance(skills, list):
                raise TypeError("invalid skills response")
            public_skills = [
                {
                    "name": item.get("name"),
                    "description": item.get("description", ""),
                    "parameters": item.get("parameters", {}),
                }
                for item in skills
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            ]
            return {"peer": _public_peer(peer), "skills": public_skills}
        except httpx.TransportError:
            raise MemoryError(code=MemoryErrorCode.PEER_UNAVAILABLE) from None
        except _PeerBodyTooLarge:
            too_large = {"reason": "response_too_large"}
            raise MemoryError(code=MemoryErrorCode.PEER_CALL_FAILED, details=too_large) from None
        except (httpx.HTTPError, TypeError, ValueError):
            raise MemoryError(code=MemoryErrorCode.PEER_CALL_FAILED) from None

    @router.post("/a2a/peers/{peer_id}/calls", openapi_extra=BOTH)
    async def call_peer(peer_id: str, body: A2ACallRequest, auth=Depends(principal)) -> dict:
        """Call a peer action; peer failures use real statuses with ``PEER_*`` codes."""
        result = await peer_call(
            peer_id, body.action, body.params, _in_workspace(auth[0], body.workspace_id)
        )
        if result["status"] == "success":
            return result
        keys = ("request_id", "trace_id", "call_chain", "peer_http_status", "reason")
        details = {key: result[key] for key in keys if key in result}
        raise MemoryError(code=PEER_CODES[result["error_code"]], details=details)

    return router
