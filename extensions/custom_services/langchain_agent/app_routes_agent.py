"""Agent routes moved from :mod:`app`: ``/agent`` and ``/prompt-templates*``."""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from extensions.auth import apikey as sk_auth
from extensions.auth import principal as auth_principal
from extensions.memory import prompt_templates
from extensions.memory.errors import MemoryError as MemoryDomainError

from . import orchestrator

logger = logging.getLogger("langchain_agent.app")


class AgentRequest(BaseModel):
    """A message for the agent, with the conversation scope (``session_id`` alias)."""

    message: str = Field(
        ...,
        min_length=1,
        max_length=8192,
        description="The user's message to the agent (at most 8192 characters).",
    )
    session_id: str | None = Field(
        default=None,
        description=(
            "Conversation scope (canonical thread_id alias, M4). Required in "
            "practice: the agent step is fail-closed and a missing scope is "
            "rejected with 400 rather than run unscoped."
        ),
    )
    prompt_template_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional authenticated-scope prompt template for model-backed mode.",
    )


class PromptTemplateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    prompt: str = Field(..., min_length=1, max_length=16000)


def create_router(*, engine, repo, live_principal) -> APIRouter:
    """Build the agent router over the injected engine/repo factories and auth dependency."""
    _db_engine = engine
    _memory_repo = repo
    require_live_principal = live_principal
    router = APIRouter()

    def _run_agent(
        claims: dict,
        tenant: dict,
        message: str,
        session_id: str | None,
        principal: auth_principal.Principal,
        prompt_template_id: str | None = None,
    ) -> dict:
        """Run the selected agent mode behind ``POST /agent``.

        The default ``memory`` mode runs the deterministic M6 slice. Optional
        ``llm`` mode uses the LangGraph recall/respond/persist graph, tenant-bound
        RAGFlow corpus, and restricted read-only RAGFlow MCP retrieval.
        """
        try:
            thread_id = auth_principal.resolve_thread_id(session_id=session_id)
        except auth_principal.AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            repo = _memory_repo()
        except RuntimeError as exc:
            logger.error("agent: memory store not configured: %s", exc)
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

        from .agent_graph import AgentUnavailable

        try:
            prompt_text = None
            if prompt_template_id:
                with _db_engine().connect() as conn:
                    try:
                        template = prompt_templates.get_template(
                            conn,
                            sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                            prompt_template_id,
                        )
                    except MemoryDomainError as exc:
                        status = 404 if exc.code.value == "NOT_FOUND" else 400
                        raise HTTPException(status_code=status, detail=exc.message) from exc
                if os.environ.get("AGENTS_MEMORY_AGENT_MODE", "memory") != "llm":
                    raise HTTPException(
                        status_code=400,
                        detail="prompt templates require model-backed agent mode",
                    )
                prompt_text = template["prompt"]
            step = orchestrator.run_agent_step(
                principal, thread_id, message, repo, prompt_template=prompt_text
            )
        except AgentUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "tenant_id": tenant["tenant_id"],
            "sub": claims["sub"],
            "principal_id": principal.principal_id,
            "session_id": session_id,
            "thread_id": step["thread_id"],
            "status": "accepted",
            "response": step["response"],
            "recalled": step["recalled"],
            "recorded_memory_id": step["recorded_memory_id"],
            "engine": step.get("engine", "memory-slice"),
            "citations": step.get("citations", []),
        }

    @router.post("/agent")
    def agent(body: AgentRequest, auth=Depends(require_live_principal)) -> dict:
        """Authenticated, tenant-scoped, memory-owning entry point for the agent.

        Verifies the bearer credential (sk_am_ key against Postgres, or a
        Supabase JWT remotely when configured), resolves the M4 canonical
        principal, then runs the configured agent step: by default it recalls
        memories scoped ``(tenant, thread_id)`` (the whole team under a team
        key), composes a deterministic response, and persists the interaction;
        optional ``llm`` mode uses the model-backed LangGraph graph. Both use
        the shared memory repo seam (see :mod:`orchestrator`); ``llm`` mode may
        retrieve tenant-bound corpus passages through the read-only RAGFlow MCP
        tool and validate citations. Bound by
        :func:`~.auth.live_principal.require_live_principal`, which admits team
        keys after a live membership check (M3); the response echoes ``tenant_id`` (team) and ``sub`` (member), which diverge under
        a team principal.
        """
        principal, claims = auth
        tenant_record = {"tenant_id": principal.tenant_id}
        return _run_agent(
            claims,
            tenant_record,
            body.message,
            body.session_id,
            principal,
            body.prompt_template_id,
        )

    @router.get("/prompt-templates")
    def list_prompt_templates(auth=Depends(require_live_principal)) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                return prompt_templates.list_templates(
                    conn, sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)
                )
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @router.post("/prompt-templates")
    def create_prompt_template(
        body: PromptTemplateRequest, auth=Depends(require_live_principal)
    ) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.create_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    body.name,
                    body.prompt,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = 409 if exc.code.value == "CONFLICT" else 400
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @router.put("/prompt-templates/{template_id}")
    def update_prompt_template(
        template_id: str, body: PromptTemplateRequest, auth=Depends(require_live_principal)
    ) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.update_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    template_id,
                    name=body.name,
                    prompt=body.prompt,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = (
                404
                if exc.code.value == "NOT_FOUND"
                else (409 if exc.code.value == "CONFLICT" else 400)
            )
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    @router.delete("/prompt-templates/{template_id}")
    def delete_prompt_template(template_id: str, auth=Depends(require_live_principal)) -> dict:
        principal, _claims = auth
        try:
            with _db_engine().connect() as conn:
                result = prompt_templates.delete_template(
                    conn,
                    sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id),
                    template_id,
                )
                conn.commit()
                return result
        except MemoryDomainError as exc:
            status = 404 if exc.code.value == "NOT_FOUND" else 400
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="memory store not configured") from exc

    return router
