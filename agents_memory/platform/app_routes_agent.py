"""``POST /am/v1/agent/messages``."""

from __future__ import annotations

import dataclasses
import os
import re
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from agents_memory.auth import apikey as sk_auth
from agents_memory.memory import prompt_templates, rls
from agents_memory.memory.errors import MemoryError as MemoryDomainError
from agents_memory.memory.errors import MemoryErrorCode

from . import orchestrator
from .auth import live_principal as live

BOTH: dict = {"x-am-credentials": ["personal", "pinned"]}
_KEY_RE = re.compile(r"[A-Za-z0-9._:-]{1,128}")


class AgentMessageRequest(BaseModel):
    """A message for the agent in one conversation thread and (optionally) a selected workspace."""

    thread_id: str = Field(..., min_length=1, max_length=128, description="Conversation thread.")
    message: str = Field(
        ...,
        min_length=1,
        max_length=8192,
        description="The user's message to the agent (at most 8192 characters).",
    )
    workspace_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="A team the caller belongs to, or 'personal'. A pinned key stays in its team.",
    )
    prompt_template_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional prompt template of the selected workspace (model-backed mode only).",
    )


def create_router(*, engine, repo, live_principal) -> APIRouter:
    """Build the agent router over the injected engine/repo factories and auth dependency."""
    router = APIRouter()

    @router.post("/agent/messages", openapi_extra=BOTH)
    def agent_message(
        body: AgentMessageRequest,
        auth=Depends(live_principal),
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict:
        """Run one agent step in the selected workspace.

        The selector resolves first (live membership; pinned keys stay put), and the selected
        workspace drives the template lookup, the agent step and the response. The default
        ``memory`` mode runs the deterministic slice; ``llm`` mode runs the LangGraph
        recall/respond/persist graph with tenant-bound RAGFlow retrieval. An
        ``Idempotency-Key`` replays the stored step only after the workspace resolves.
        """
        if idempotency_key is not None and not _KEY_RE.fullmatch(idempotency_key):
            raise MemoryDomainError(
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"fields": [{"field": "idempotency_key", "reason": "invalid_format"}]},
            )
        principal, _claims = auth
        identity = sk_auth.Identity(tenant=principal.tenant_id, user=principal.user_id)
        identity = live.resolve_workspace_for(identity, body.workspace_id)
        principal = dataclasses.replace(principal, tenant_id=identity.tenant)

        from .agent_graph import AgentUnavailable

        prompt_text = None
        if body.prompt_template_id:
            with rls.connect(engine(), tenant=identity.tenant, user=identity.user) as conn:
                template = prompt_templates.get_template(conn, identity, body.prompt_template_id)
            if os.environ.get("AGENTS_MEMORY_AGENT_MODE", "memory") != "llm":
                # Contract section 7: prompt templates outside model-backed mode are a CONFLICT.
                raise MemoryDomainError(
                    code=MemoryErrorCode.CONFLICT, details={"reason": "agent_mode"}
                )
            prompt_text = template["prompt"]
        try:
            step = orchestrator.run_agent_step(
                principal,
                body.thread_id,
                body.message,
                repo(),
                prompt_template=prompt_text,
                idempotency_key=f"agent:{idempotency_key}" if idempotency_key else None,
            )
        except AgentUnavailable as exc:
            raise MemoryDomainError(
                code=MemoryErrorCode.MODEL_UNAVAILABLE, details={"reason": exc.reason}
            ) from exc
        return {
            "thread_id": step["thread_id"],
            "reply": step["response"],
            "citations": step.get("citations", []),
            "recalled": step["recalled"],
            "memory_id": step["recorded_memory_id"],
            "engine": step.get("engine", "memory-slice"),
            "workspace_id": identity.tenant,
            "usage": step.get(
                "usage", {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
            ),
            "warnings": step.get("warnings", []),
            "replayed": step.get("replayed", False),
        }

    return router
