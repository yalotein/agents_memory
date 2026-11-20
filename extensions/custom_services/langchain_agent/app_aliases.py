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

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from extensions.auth import apikey as sk_auth
from extensions.memory import accounts, prompt_templates
from extensions.memory.web_api import PRIVATE_HEADERS

from .app import Page
from .app_routes_auth import EmailRequest, LoginRequest, SetPasswordRequest
from .app_routes_keys import CreateKeyRequest
from .auth import live_principal


class ProvisionKeyRequest(BaseModel):
    """The 0.1.x key request: ``team`` is the v1 ``workspace_id``."""

    label: str | None = Field(default=None, max_length=256)
    host: str | None = Field(default=None, max_length=256)
    team: str | None = Field(default=None, max_length=64)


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
        # The JWT plane never provisioned (until P5-2 removes it); a key or session is the credential.
        return {**body, "sub": principal.user_id, "tenant_id": principal.tenant_id,
                "provisioned": principal.auth_method != "jwt"}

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

    # The B-5 prompt-template REST handlers, moved unchanged from app_routes_agent.
    @router.get("/prompt-templates", dependencies=_successor("/am/v1/tools/list_prompt_templates"))
    def list_prompt_templates(auth=Depends(live)) -> dict:
        principal, _claims = auth
        with live_principal.engine().connect() as conn:
            return prompt_templates.list_templates(conn, _identity(principal))

    @router.post("/prompt-templates", dependencies=_successor("/am/v1/tools/create_prompt_template"))
    def create_prompt_template(body: PromptTemplateRequest, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with live_principal.engine().connect() as conn:
            result = prompt_templates.create_template(conn, _identity(principal), body.name, body.prompt)
            conn.commit()
            return result

    @router.put("/prompt-templates/{template_id}", dependencies=_successor("/am/v1/tools/update_prompt_template"))
    def update_prompt_template(template_id: str, body: PromptTemplateRequest, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with live_principal.engine().connect() as conn:
            result = prompt_templates.update_template(
                conn, _identity(principal), template_id, name=body.name, prompt=body.prompt
            )
            conn.commit()
            return result

    @router.delete("/prompt-templates/{template_id}", dependencies=_successor("/am/v1/tools/delete_prompt_template"))
    def delete_prompt_template(template_id: str, auth=Depends(live)) -> dict:
        principal, _claims = auth
        with live_principal.engine().connect() as conn:
            result = prompt_templates.delete_template(conn, _identity(principal), template_id)
            conn.commit()
            return result

    return router
