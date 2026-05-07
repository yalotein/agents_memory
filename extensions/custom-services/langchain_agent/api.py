"""
标题: FastAPI 应用 - /agent（真 Agent）+ /chat（固定链路）+ ragflow MCP 调试接口

Input:
 - HTTP requests

Output:
 - JSON responses

Why:
 - 给前端/调用方提供稳定入口，同时可直接验证 MCP tools 与 Supabase memory。\n+
References:
 - FastAPI - https://fastapi.tiangolo.com/

Calls:
 - TrueAgent.run_agent_turn
 - build_chat_chain
 - RagflowMcpClient.list_tools/call_tool
 - SupabaseRlsMemory
"""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException

from .enhanced_agent_runner import EnhancedTrueAgent
from .chain import build_chat_chain
from .config import get_settings
from .models import (
    AgentRequest,
    AgentResponse,
    ChatRequest,
    ChatResponse,
    RagflowCallRequest,
    RagflowCallResponse,
    RagflowToolsResponse,
)
from .ragflow_mcp import RagflowMcpError, RagflowMcpTransportError, RagflowMcpToolError, RagflowMcpClient
from .supabase_memory import SupabaseAuthError, SupabaseRequestError, SupabaseRlsMemory

# A2A 相关导入
from extensions.a2a.server import app as a2a_app, init_registry, register_handler
from extensions.a2a.models import A2ARequest
from . import a2a_handlers

logger = logging.getLogger(__name__)


def _extract_bearer_token(authorization: str | None) -> str:
    auth = (authorization or "").strip()
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header (expected Bearer token).")
    token = auth.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty Bearer token.")
    return token


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="ragflow-langchain-agent", version="0.0.1")

    memory = SupabaseRlsMemory(supabase_url=s.supabase_url, supabase_anon_key=s.supabase_anon_key)
    ragflow = RagflowMcpClient(mcp_url=s.ragflow_mcp_url)
    chat_chain = build_chat_chain(memory=memory, ragflow=ragflow, default_dataset_ids=s.ragflow_dataset_ids)
    true_agent = EnhancedTrueAgent(settings=s, memory=memory, ragflow=ragflow)

    # ========== A2A 初始化 ==========
    # 初始化 A2A Registry
    a2a_config_path = os.getenv("A2A_CONFIG_PATH", "config/agents.yaml")
    my_agent_id = os.getenv("A2A_AGENT_ID", "ragflow_agent")

    try:
        registry = init_registry(config_path=a2a_config_path, my_agent_id=my_agent_id)
        logger.info(f"A2A Registry initialized: agent_id={my_agent_id}, config={a2a_config_path}")
    except Exception as e:
        logger.warning(f"A2A Registry initialization failed: {e}. A2A features may be limited.")

    # 初始化 A2A Handlers
    try:
        a2a_handlers.init_a2a_handlers(agent=true_agent, ragflow=ragflow)

        # 注册 A2A Handlers
        for action_name in a2a_handlers.list_actions():
            handler = a2a_handlers.get_handler(action_name)
            if handler:
                register_handler(action_name, handler)
                logger.info(f"Registered A2A handler: {action_name}")
    except Exception as e:
        logger.warning(f"A2A Handlers initialization failed: {e}")

    # 挂载 A2A Server 到 /a2a 路径
    app.mount("/a2a", a2a_app)
    logger.info("A2A Server mounted at /a2a")
    # ========== A2A 初始化结束 ==========

    async def _jwt_dep(authorization: str | None = Header(default=None, alias="Authorization")) -> str:
        return _extract_bearer_token(authorization)

    @app.get("/health")
    async def health() -> dict:
        return {"ok": True}

    @app.post("/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest, jwt: str = Depends(_jwt_dep)) -> ChatResponse:
        try:
            out: dict[str, Any] = await chat_chain.ainvoke(
                {
                    "jwt": jwt,
                    "session_id": req.session_id,
                    "message": req.message,
                    "dataset_ids": req.dataset_ids,
                    "history_limit": req.history_limit,
                }
            )
            return ChatResponse(
                session_id=str(out.get("session_id") or ""),
                answer=str(out.get("answer") or ""),
                reference=(out.get("reference") if isinstance(out.get("reference"), list) else []),
                raw_ragflow=(out.get("raw") if req.debug else None),
            )
        except SupabaseAuthError as e:
            raise HTTPException(status_code=401, detail=str(e)) from e
        except SupabaseRequestError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        except RagflowMcpTransportError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except RagflowMcpError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.post("/agent", response_model=AgentResponse)
    async def agent(req: AgentRequest, jwt: str = Depends(_jwt_dep)) -> AgentResponse:
        if not s.openrouter_api_key:
            raise HTTPException(status_code=500, detail="OPENROUTER_API_KEY is required for /agent")
        try:
            out = await true_agent.run_agent_turn(
                jwt=jwt,
                session_id=req.session_id,
                message=req.message,
                history_limit=req.history_limit,
                debug=req.debug,
            )
            return AgentResponse(session_id=str(out["session_id"]), answer=str(out["answer"]), trace=out.get("trace"))
        except SupabaseAuthError as e:
            raise HTTPException(status_code=401, detail=str(e)) from e
        except SupabaseRequestError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        except RagflowMcpTransportError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except RagflowMcpError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.get("/ragflow/tools", response_model=RagflowToolsResponse)
    async def ragflow_tools() -> RagflowToolsResponse:
        try:
            tools = await ragflow.list_tools()
            return RagflowToolsResponse(tools=tools)
        except RagflowMcpTransportError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except RagflowMcpError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.post("/ragflow/call", response_model=RagflowCallResponse)
    async def ragflow_call(req: RagflowCallRequest) -> RagflowCallResponse:
        try:
            payload = await ragflow.call_tool(name=req.name, arguments=req.arguments)
            return RagflowCallResponse(payload=payload)
        except RagflowMcpTransportError as e:
            raise HTTPException(status_code=504, detail=str(e)) from e
        except RagflowMcpToolError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        except RagflowMcpError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    return app


app = create_app()

