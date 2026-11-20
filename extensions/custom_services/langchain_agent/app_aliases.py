"""Root aliases of ``/am/v1`` routes for the 0.2.x window (removed in 0.3.0).

Each alias calls the v1 endpoint function, keeps the old status code, adds the
listed legacy keys to the v1 body, and answers with ``Deprecation: true`` plus
``Link: </am/v1/...>; rel="successor-version"`` (errors included, see
:func:`add_deprecation_headers`). The ``/prompt-templates`` REST handlers live
here unchanged; their successor is the ``*_prompt_template(s)`` RPC.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from extensions.auth import apikey as sk_auth
from extensions.memory import accounts, prompt_templates, rls
from extensions.memory.errors import invalid_field
from extensions.memory.web_api import PRIVATE_HEADERS

from . import a2a_web
from .app import Page
from .app_routes_agent import AgentMessageRequest
from .app_routes_auth import EmailRequest, LoginRequest, SetPasswordRequest
from .app_routes_keys import CreateKeyRequest
from .app_routes_teams import (
    USER_ID_PATTERN,
    AccountRef,
    CreateTeamRequest,
    RetentionRequest,
    RetentionRunRequest,
    RoleRequest,
)
from .auth import live_principal


class ProvisionKeyRequest(BaseModel):
    """The 0.1.x key request: ``team`` is the v1 ``workspace_id``."""

    label: str | None = Field(default=None, max_length=256)
    host: str | None = Field(default=None, max_length=256)
    team: str | None = Field(default=None, max_length=64)


class LegacyCreateTeamRequest(BaseModel):
    """The 0.1.x team request: ``display_name`` is the v1 ``name``."""

    display_name: str | None = Field(default=None, max_length=256)


class LegacyInviteRequest(BaseModel):
    """The 0.1.x invite request: ``invitee_sub`` is the v1 ``user_id``."""

    invitee_sub: str = Field(..., min_length=1, max_length=256, pattern=USER_ID_PATTERN)
    role: Literal["owner", "member"]


class LegacyRetentionRequest(BaseModel):
    """The 0.1.x retention request: ``days`` / ``document_days``."""

    days: int = Field(..., ge=1)
    document_days: int | None = Field(None, ge=1)


class LegacyAgentRequest(BaseModel):
    """The 0.1.x agent request: ``session_id`` is the v1 ``thread_id``."""

    message: str = Field(..., min_length=1, max_length=8192)
    session_id: str | None = Field(default=None, max_length=128)
    prompt_template_id: str | None = Field(default=None, min_length=1, max_length=64)


class LegacyA2ACallRequest(a2a_web.A2ACallRequest):
    """The 0.1.x call request: ``peer_id`` moved into the v1 path."""

    peer_id: str = Field(..., min_length=1, max_length=80)


class PromptTemplateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    prompt: str = Field(..., min_length=1, max_length=16000)


def _successor(path: str) -> list:
    """A route dependency (runs before auth) that names the v1 successor of this request."""

    def mark(request: Request) -> None:
        request.state.successor = path.format(**request.path_params)

    return [Depends(mark)]


def add_deprecation_headers(app: FastAPI) -> None:
    """Add ``Deprecation`` and ``Link`` to every response of an alias route, errors included."""

    @app.middleware("http")
    async def deprecation(request: Request, call_next):
        response = await call_next(request)
        successor = getattr(request.state, "successor", None)
        if successor:
            response.headers["Deprecation"] = "true"
            response.headers["Link"] = f'<{successor}>; rel="successor-version"'
        return response


def _connect(principal):
    """The credential's checked RLS context (the live principal already checked membership)."""
    return rls.connect(live_principal.engine(), tenant=principal.tenant_id, user=principal.user_id)


def _identity(principal) -> sk_auth.Identity:
    return sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)


def create_alias_router(v1: dict[str, Callable]) -> APIRouter:
    """Root aliases over ``v1``, the ``/am/v1`` endpoint functions by route name."""
    router = APIRouter(include_in_schema=False)
    personal = live_principal.require_personal_identity
    live = live_principal.require_live_principal

    @router.get("/tenant", dependencies=_successor("/am/v1/me"))
    def tenant(auth=Depends(personal)) -> dict:
        principal, _claims = auth
        body = v1["me"](auth=auth)
        # A key or a native session is always provisioned.
        return {**body, "sub": principal.user_id, "tenant_id": principal.tenant_id, "provisioned": True}

    @router.post("/login", dependencies=_successor("/am/v1/auth/session"))
    def login(body: LoginRequest) -> dict:
        session = v1["create_session"](body=body)
        user = {"id": session["user_id"], "email": session["email"]}
        return {**session, "expires_in": accounts.SESSION_TTL_S, "refresh_token": None, "user": user}

    @router.post("/auth/password", status_code=204, dependencies=_successor("/am/v1/auth/password"))
    def set_password(body: SetPasswordRequest):
        return v1["set_password"](body=body)

    @router.post("/magic-link", dependencies=_successor("/am/v1/auth/magic-link"))
    def magic_link(body: EmailRequest, request: Request) -> dict:
        v1["magic_link"](body=body, request=request)
        return {}

    @router.post("/provision-key", dependencies=_successor("/am/v1/keys"))
    def provision_key(body: ProvisionKeyRequest, auth=Depends(personal)) -> dict:
        request = CreateKeyRequest(label=body.label, host=body.host, workspace_id=body.team)
        minted = v1["create_key"](body=request, response=Response(), auth=auth)
        user_id = auth[0].user_id
        return {**minted, "tenant_id": body.team or user_id, "user_id": user_id}

    @router.get("/keys", dependencies=_successor("/am/v1/keys"))
    def list_keys(auth=Depends(personal), include_revoked: bool = Query(False)) -> dict:
        body = v1["list_keys"](auth=auth, include_revoked=include_revoked, page=Page(limit=500, offset=0))
        for key in body["keys"]:
            key["tenant"] = key["pinned_workspace_id"] or auth[0].user_id
        return body

    @router.delete("/keys/{key_id}", dependencies=_successor("/am/v1/keys/{key_id}"))
    def revoke_key(key_id: str, auth=Depends(personal)) -> dict:
        v1["revoke_key"](key_id=key_id, auth=auth)
        return {"revoked": True}

    @router.get("/memory/tools", dependencies=_successor("/am/v1/tools"))
    async def memory_tools(identity=Depends(live_principal.require_identity)):
        response = await v1["list_tools"](identity=identity)
        body = json.loads(response.body)
        for tool in body["tools"]:
            tool["schema"] = tool["input_schema"]
        return JSONResponse(body, headers=PRIVATE_HEADERS)

    @router.post("/memory/tools/{name}", dependencies=_successor("/am/v1/tools/{name}"))
    async def memory_tool(name: str, request: Request, identity=Depends(live_principal.require_identity)):
        return await v1["call_tool"](mcp=name, request=request, identity=identity)

    _add_team_aliases(router, v1, personal)
    _add_agent_aliases(router, v1, live)

    # The B-5 prompt-template REST handlers, moved unchanged from app_routes_agent.
    @router.get("/prompt-templates", dependencies=_successor("/am/v1/tools/list_prompt_templates"))
    def list_prompt_templates(auth=Depends(live)) -> dict:
        principal, _claims = auth
        with _connect(principal) as conn:
            return prompt_templates.list_templates(conn, _identity(principal))

    @router.post("/prompt-templates", dependencies=_successor("/am/v1/tools/create_prompt_template"))
    def create_prompt_template(body: PromptTemplateRequest, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with _connect(principal) as conn:
            result = prompt_templates.create_template(conn, _identity(principal), body.name, body.prompt)
            conn.commit()
            return result

    @router.put("/prompt-templates/{template_id}", dependencies=_successor("/am/v1/tools/update_prompt_template"))
    def update_prompt_template(template_id: str, body: PromptTemplateRequest, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with _connect(principal) as conn:
            result = prompt_templates.update_template(
                conn, _identity(principal), template_id, name=body.name, prompt=body.prompt
            )
            conn.commit()
            return result

    @router.delete("/prompt-templates/{template_id}", dependencies=_successor("/am/v1/tools/delete_prompt_template"))
    def delete_prompt_template(template_id: str, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with _connect(principal) as conn:
            result = prompt_templates.delete_template(conn, _identity(principal), template_id)
            conn.commit()
            return result

    return router


def _add_team_aliases(router: APIRouter, v1: dict[str, Callable], personal: Callable) -> None:
    """Root ``/teams*`` and ``/invites*``: 200 where the 0.1.x route said 200, legacy keys added."""
    teams_v1 = "/am/v1/teams/{tenant}"

    @router.post("/teams", dependencies=_successor("/am/v1/teams"))
    def create_team(body: LegacyCreateTeamRequest, auth=Depends(personal)) -> dict:
        # model_construct: the 0.1.x route allowed a team without a name.
        made = v1["create_team"](body=CreateTeamRequest.model_construct(name=body.display_name),
                                 response=Response(), auth=auth, idempotency_key=None)
        return {**made, "team": made["team_id"], "display_name": made["name"]}

    @router.get("/teams", dependencies=_successor("/am/v1/teams"))
    def list_teams(auth=Depends(personal)) -> dict:
        return v1["list_teams"](auth=auth, page=Page(limit=500, offset=0))

    @router.get("/teams/{tenant}/members", dependencies=_successor(teams_v1 + "/members"))
    def list_members(tenant: str, auth=Depends(personal)) -> dict:
        return v1["list_members"](team_id=tenant, auth=auth, page=Page(limit=500, offset=0))

    @router.post("/teams/{tenant}/members", dependencies=_successor(teams_v1 + "/members"))
    def add_member(tenant: str, body: AccountRef, request: Request, auth=Depends(personal)) -> dict:
        added = v1["add_member"](team_id=tenant, body=body, request=request, response=Response(), auth=auth)
        return {**added, "team": tenant}

    @router.post("/teams/{tenant}/invites", dependencies=_successor(teams_v1 + "/invites"))
    def create_invite(tenant: str, body: LegacyInviteRequest, request: Request, auth=Depends(personal)) -> dict:
        ref = AccountRef(user_id=body.invitee_sub, role=body.role)
        made = v1["create_invite"](team_id=tenant, body=ref, request=request, response=Response(), auth=auth)
        return {**made, "team": tenant, "invitee_sub": made["user_id"], "invited_by": auth[0].user_id}

    @router.post("/invites/{invite_id}/accept", dependencies=_successor("/am/v1/invites/{invite_id}/accept"))
    def accept_invite(invite_id: str, auth=Depends(personal)) -> dict:
        body = v1["accept_invite"](invite_id=invite_id, auth=auth)
        return {**body, "team": body["team_id"]}

    @router.post("/invites/{invite_id}/decline", dependencies=_successor("/am/v1/invites/{invite_id}/decline"))
    def decline_invite(invite_id: str, auth=Depends(personal)) -> dict:
        body = v1["decline_invite"](invite_id=invite_id, auth=auth)
        return {**body, "team": body["team_id"]}

    @router.post("/teams/{tenant}/members/{sub}/role", dependencies=_successor(teams_v1 + "/members/{sub}"))
    def change_member_role(tenant: str, sub: str, body: RoleRequest, auth=Depends(personal)) -> dict:
        changed = v1["change_member_role"](team_id=tenant, user_id=sub, body=body, auth=auth)
        return {**changed, "team": tenant}

    @router.delete("/teams/{tenant}/members/{sub}", dependencies=_successor(teams_v1 + "/members/{sub}"))
    def remove_member(tenant: str, sub: str, auth=Depends(personal)) -> dict:
        v1["remove_member"](team_id=tenant, user_id=sub, auth=auth)
        return {"removed": True}

    @router.get("/teams/{tenant}/retention", dependencies=_successor(teams_v1 + "/retention"))
    def get_retention(tenant: str, auth=Depends(personal)) -> dict:
        return {**v1["get_retention"](team_id=tenant, auth=auth), "team": tenant}

    @router.post("/teams/{tenant}/retention", dependencies=_successor(teams_v1 + "/retention"))
    def set_retention(tenant: str, body: LegacyRetentionRequest, auth=Depends(personal)) -> dict:
        policy = RetentionRequest(retention_days=body.days, document_retention_days=body.document_days)
        saved = v1["set_retention"](team_id=tenant, body=policy, auth=auth)
        return {**saved, "team": tenant, "set_by": auth[0].user_id}

    @router.post("/teams/{tenant}/retention/enforce", dependencies=_successor(teams_v1 + "/retention/runs"))
    def enforce_retention(tenant: str, auth=Depends(personal)) -> dict:
        # From 0.2.0 the root alias is a dry run too; a real purge needs the v1 confirm_team_id.
        run = v1["run_retention"](team_id=tenant, body=RetentionRunRequest(), auth=auth)
        return {**run, "retention_days": v1["get_retention"](team_id=tenant, auth=auth)["retention_days"]}


def _add_agent_aliases(router: APIRouter, v1: dict[str, Callable], live: Callable) -> None:
    """Root ``/agent`` and ``/a2a/*``: the key's own workspace, 0.1 bodies (peer failures stay 200)."""

    @router.post("/agent", dependencies=_successor("/am/v1/agent/messages"))
    def agent(body: LegacyAgentRequest, auth=Depends(live)) -> dict:
        principal, claims = auth
        if not (body.session_id or "").strip():
            raise invalid_field("session_id", "missing")
        request = AgentMessageRequest(thread_id=body.session_id, message=body.message,
                                      prompt_template_id=body.prompt_template_id)
        reply = v1["agent_message"](body=request, auth=auth)
        return {**reply, "tenant_id": reply["workspace_id"], "sub": claims["sub"],
                "principal_id": principal.principal_id, "session_id": body.session_id,
                "status": "accepted", "response": reply["reply"], "recorded_memory_id": reply["memory_id"]}

    @router.get("/a2a/peers", dependencies=_successor("/am/v1/a2a/peers"))
    def list_peers(auth=Depends(live)) -> dict:
        return v1["list_peers"](auth=auth)

    @router.get("/a2a/peers/{peer_id}/skills", dependencies=_successor("/am/v1/a2a/peers/{peer_id}/skills"))
    async def list_peer_skills(peer_id: str, auth=Depends(live)) -> dict:
        return await v1["list_peer_skills"](peer_id=peer_id, auth=auth)

    def _call_successor(request: Request, body: LegacyA2ACallRequest) -> None:
        request.state.successor = f"/am/v1/a2a/peers/{body.peer_id}/calls"

    @router.post("/a2a/call", dependencies=[Depends(_call_successor)])
    async def call_peer(body: LegacyA2ACallRequest, auth=Depends(live)) -> dict:
        # 0.2.x keeps the 0.1 200-with-status-failed body for peer failures.
        return await a2a_web.peer_call(body.peer_id, body.action, body.params, auth[0])
