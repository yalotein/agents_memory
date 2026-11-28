"""
Demo Agent - 用于真实多智能体测试的轻量级 Agent

这是一个简化版的 Agent 实现，用于测试 A2A 通信和记忆层功能。
"""

import asyncio
import logging
import os
import uuid
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

# Canonical A2A skill list lives in agents_memory/testing/a2a_skills_contract.py
# (test-only module) — single source of truth for the /a2a/skills response. We
# try the package import first (when the repo root is on sys.path, e.g. under
# pytest), then fall back to a direct file load so the agent still works when
# baked into the container at /app/main.py (where the agents_memory package is
# not importable).
try:  # pragma: no cover - import-path shim
    from agents_memory.testing.a2a_skills_contract import get_demo_a2a_skills
except Exception:  # pragma: no cover - container fallback

    def get_demo_a2a_skills() -> list[dict[str, Any]]:
        """Fallback canonical skill list (kept in sync with
        agents_memory/testing/a2a_skills_contract.py)."""
        return [
            {
                "name": "chat",
                "description": "处理聊天消息",
                "parameters": {
                    "message": "string (required)",
                    "session_id": "string (optional)",
                },
            },
            {
                "name": "ask_opinion",
                "description": "询问对某个问题的看法",
                "parameters": {"question": "string (required)"},
            },
            {
                "name": "ask_peer",
                "description": "代表调用方再调用另一个 Agent (agent-initiated chain)",
                "parameters": {
                    "target": "string (required)",
                    "action": "string (required)",
                    "params": "object (optional)",
                },
            },
            {
                "name": "health_check",
                "description": "健康检查",
                "parameters": {},
            },
        ]

# ============== 配置 ==============

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    level=LOG_LEVEL,
    format="[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

AGENT_ID = os.getenv("AGENT_ID", "agent_demo")
AGENT_NAME = os.getenv("AGENT_NAME", "Demo")
A2A_API_KEY = os.getenv("A2A_API_KEY", "sk_test_key")
A2A_CONFIG_PATH = os.getenv("A2A_CONFIG_PATH", "/app/config/test_agents.yaml")
# Optional LLM reply path (default off): any OpenAI-compatible chat endpoint.
A2A_AGENT_LLM = os.getenv("A2A_AGENT_LLM", "0").lower() in ("1", "true", "yes", "on")

try:  # pragma: no cover - import-path shim (package under pytest, top-level in the container)
    from .demo_models import A2ARequest, A2AResponse, AskRequest, ChatRequest, ChatResponse
    from .demo_state import AgentState
except ImportError:  # pragma: no cover
    from demo_models import A2ARequest, A2AResponse, AskRequest, ChatRequest, ChatResponse
    from demo_state import AgentState

agent_state = AgentState()

# ============== A2A 客户端 ==============


class A2AClient:
    """A2A 客户端"""

    def __init__(self):
        self.timeout = 30.0

    async def call(
        self, target_agent: str, action: str, params: dict[str, Any], trace_id: str | None = None
    ) -> A2AResponse:
        """调用另一个 Agent"""
        if target_agent not in agent_state.other_agents:
            return A2AResponse(
                request_id="unknown", status="failed", error=f"Unknown agent: {target_agent}"
            )

        target_info = agent_state.other_agents[target_agent]
        url = f"{target_info['base_url']}/a2a/call"

        request = A2ARequest(
            agent_type=target_agent, action=action, params=params, request_id=str(uuid.uuid4())
        )

        headers = {
            # The receiver verifies this against the CALLER's per-agent key.
            "X-Agent-API-Key": agent_state.own_key,
            "X-Request-ID": request.request_id,
            "X-Caller-Agent": AGENT_ID,
        }
        if trace_id:
            headers["X-Trace-ID"] = trace_id

        logger.info(f"[A2A] {AGENT_ID} -> {target_agent}: action={action}")

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(url, json=request.model_dump(), headers=headers)
                response.raise_for_status()
                result = A2AResponse(**response.json())
                logger.info(f"[A2A] {AGENT_ID} <- {target_agent}: status={result.status}")
                return result
        except Exception as e:
            logger.error(f"[A2A] Call failed: {e}")
            return A2AResponse(
                request_id=request.request_id or "unknown",
                status="failed",
                error=str(e),
                trace_id=trace_id,
            )


a2a_client = A2AClient()

# ============== FastAPI 应用 ==============

app = FastAPI(
    title=f"{AGENT_NAME} Agent", description="Demo Agent for multi-agent testing", version="1.0.0"
)

# ============== 处理器逻辑 ==============


async def process_message(message: str, session_id: str, trace_id: str | None = None) -> str:
    """处理消息并生成回复"""
    # 添加到记忆
    agent_state.add_message(session_id, "user", message)

    # 获取上下文
    context = agent_state.get_context_str(session_id)

    # 简单的回复逻辑（实际应用中会调用 LLM）
    reply = await asyncio.to_thread(_generate_reply, message, context)

    # 添加回复到记忆
    agent_state.add_message(session_id, AGENT_NAME, reply)

    return reply


def _llm_reply(message: str, context: str) -> str | None:
    """Reply via an OpenAI-compatible chat endpoint; None on any failure."""
    base = os.getenv("RAGFLOW_LLM_BASE_URL", "").rstrip("/")
    key, model = os.getenv("RAGFLOW_LLM_API_KEY", ""), os.getenv("OPENROUTER_CHAT_MODEL", "")
    if not (base and key and model):
        return None
    try:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "max_tokens": 120,
                "messages": [
                    {
                        "role": "system",
                        "content": f"You are {AGENT_NAME}, one agent in a small multi-agent demo. "
                        "Answer the last message in at most two short sentences.",
                    },
                    {
                        "role": "user",
                        "content": f"Conversation so far:\n{context}\n\nLast message: {message}",
                    },
                ],
            },
            timeout=20,
        )
        r.raise_for_status()
        return (r.json()["choices"][0]["message"]["content"] or "").strip() or None
    except Exception as e:  # safe fallback to the canned reply
        logger.warning(f"[LLM] fallback to canned reply: {type(e).__name__}")
        return None


def _generate_reply(message: str, context: str) -> str:
    """生成回复（简化版；A2A_AGENT_LLM=1 时先尝试 LLM）"""
    if A2A_AGENT_LLM and (llm := _llm_reply(message, context)):
        return llm
    message_lower = message.lower()

    # 问候
    if any(word in message_lower for word in ["你好", "hello", "hi"]):
        return f"你好！我是 {AGENT_NAME}，很高兴为你服务。"

    # 询问其他 Agent
    if "beta" in message_lower and "怎么" in message_lower:
        return "让我来询问 Beta 这个问题..."
    if "gamma" in message_lower and "怎么" in message_lower:
        return "让我来询问 Gamma 这个问题..."

    # 技术讨论
    if "多智能体" in message or "a2a" in message_lower:
        return "关于多智能体系统，我认为需要考虑：1. A2A 通信协议 2. 服务发现 3. 记忆管理。"

    if "orchestrator" in message_lower:
        return "Orchestrator 模式适合统一路由入口，但 A2A 直连延迟更低。"

    # 默认回复
    return f"你说的是「{message}」对吧？我是 {AGENT_NAME}，我可以帮你处理这个问题。"


# ============== 端点 ==============


@app.get("/health")
async def health_check():
    """健康检查"""
    return {
        "status": "healthy",
        "agent_id": agent_state.agent_id,
        "agent_name": agent_state.agent_name,
        "capabilities": agent_state.capabilities,
        "known_agents": list(agent_state.other_agents.keys()),
        "sessions": len(agent_state.memory),
    }


@app.post("/chat")
async def chat(
    request: ChatRequest,
    agent_api_key: str = Header("", alias="X-Agent-API-Key"),
) -> ChatResponse:
    """聊天端点 — requires THIS agent's own key, like /a2a/ask."""
    import uuid

    if not agent_state.verify_caller(AGENT_ID, agent_api_key):
        raise HTTPException(status_code=401, detail="Invalid agent credentials")

    session_id = request.session_id or str(uuid.uuid4())
    trace_id = str(uuid.uuid4())

    logger.info(f"[Chat] session={session_id} message={request.message[:50]}")

    # 检查是否需要调用其他 Agent
    message_lower = request.message.lower()
    target_agent = None

    if "beta" in message_lower and agent_state.agent_id != "agent_beta":
        target_agent = "agent_beta"
    elif "gamma" in message_lower and agent_state.agent_id != "agent_gamma":
        target_agent = "agent_gamma"
    elif "alpha" in message_lower and agent_state.agent_id != "agent_alpha":
        target_agent = "agent_alpha"

    if target_agent and target_agent in agent_state.other_agents:
        # 调用其他 Agent
        result = await a2a_client.call(
            target_agent=target_agent,
            action="chat",
            params={"message": request.message, "session_id": session_id},
            trace_id=trace_id,
        )

        if result.status == "success" and result.data:
            reply = result.data.get("reply", "抱歉，没有收到回复。")
        else:
            reply = f"抱歉，联系 {target_agent} 失败：{result.error}"
    else:
        # 本地处理
        reply = await process_message(request.message, session_id, trace_id)

    return ChatResponse(reply=reply, session_id=session_id, trace_id=trace_id)


async def ask_peer(target: str, action: str, params: dict[str, Any], trace_id: str | None) -> dict:
    """Call a peer with this agent's own key; the trace id rides along unchanged."""
    result = await a2a_client.call(target, action, params, trace_id=trace_id)
    return {
        "target": target,
        "status": result.status,
        "data": result.data,
        "error": result.error,
        "trace_id": result.trace_id or trace_id,
    }


@app.post("/a2a/ask")
async def a2a_ask(
    request: AskRequest,
    trace_id: str | None = Header(None, alias="X-Trace-ID"),
    agent_api_key: str = Header("", alias="X-Agent-API-Key"),
):
    """Agent-initiated call: {target, action, params} -> this agent calls the peer.

    The operator must present THIS agent's own key (401 otherwise). 502 when the peer refused or
    failed (the error text carries the peer's HTTP status).
    """
    if not agent_state.verify_caller(AGENT_ID, agent_api_key):
        raise HTTPException(status_code=401, detail="Invalid agent credentials")
    trace_id = trace_id or str(uuid.uuid4())
    out = await ask_peer(request.target, request.action, request.params, trace_id)
    return JSONResponse(status_code=200 if out["status"] == "success" else 502, content=out)


@app.post("/a2a/call")
async def a2a_call(
    request: A2ARequest,
    agent_api_key: str = Header(..., alias="X-Agent-API-Key"),
    request_id: str = Header(..., alias="X-Request-ID"),
    caller_agent: str = Header(..., alias="X-Caller-Agent"),
    trace_id: str | None = Header(None, alias="X-Trace-ID"),
):
    """A2A 调用端点"""
    logger.info(f"[A2A In] {caller_agent} -> {AGENT_ID}: action={request.action}")

    # Per-caller authentication: verify the presented X-Agent-API-Key against
    # the expected key for X-Caller-Agent using a constant-time comparison.
    # Unknown caller OR key mismatch -> 401.
    if not agent_state.verify_caller(caller_agent, agent_api_key):
        raise HTTPException(status_code=401, detail="Invalid or unknown caller credentials")

    # Authorization (ACL): caller must be permitted to call THIS agent, and the
    # action must be permitted for THIS agent. Either failure -> 403.
    if not agent_state.caller_allowed(caller_agent):
        raise HTTPException(
            status_code=403,
            detail=f"Caller {caller_agent} is not permitted to call {agent_state.agent_id}",
        )
    if not agent_state.action_allowed(request.action):
        raise HTTPException(
            status_code=403,
            detail=f"Action {request.action} is not permitted on {agent_state.agent_id}",
        )

    try:
        if request.action == "health_check":
            data = {"status": "healthy", "agent_id": AGENT_ID, "agent_name": AGENT_NAME}
        elif request.action == "chat":
            message = request.params.get("message", "")
            session_id = request.params.get("session_id", "default")
            reply = await process_message(message, session_id, trace_id)
            data = {"reply": reply, "session_id": session_id}
        elif request.action == "ask_opinion":
            # 模拟不同 Agent 的不同观点 (the demo returns canned opinions; the
            # question param is intentionally not used by this stub)
            if AGENT_ID == "agent_beta":
                reply = f"（{AGENT_NAME}）我认为这个问题需要考虑性能和可维护性的平衡。"
            elif AGENT_ID == "agent_gamma":
                reply = f"（{AGENT_NAME}）建议我们先用 A2A 模式，后续再考虑是否需要 Orchestrator。"
            else:
                reply = f"（{AGENT_NAME}）我觉得这个想法不错，可以继续深入讨论。"
            data = {"opinion": reply}
        elif request.action == "ask_peer":
            p = request.params
            data = await ask_peer(
                p.get("target", ""), p.get("action", ""), p.get("params") or {}, trace_id
            )
        elif request.action == "get_capabilities":
            data = {"agent_id": AGENT_ID, "capabilities": agent_state.capabilities}
        elif request.action == "list_agents":
            data = {"agents": list(agent_state.other_agents.keys())}
        else:
            # Unknown action: reject with HTTP 400 and a failed-status body.
            error_msg = f"Unknown action: {request.action}"
            failed = A2AResponse(
                request_id=request_id,
                status="failed",
                error=error_msg,
                trace_id=trace_id,
            )
            return JSONResponse(
                status_code=400,
                content=failed.model_dump(mode="json"),
            )

        return A2AResponse(request_id=request_id, status="success", data=data, trace_id=trace_id)
    except Exception as e:
        logger.exception("[A2A] request failed")
        return A2AResponse(request_id=request_id, status="failed", error=str(e), trace_id=trace_id)


@app.get("/a2a/agents")
async def list_agents():
    """列出所有已知 Agent"""
    return {
        "my_agent_id": AGENT_ID,
        "my_agent_name": AGENT_NAME,
        "agents": agent_state.other_agents,
    }


@app.get("/a2a/skills")
async def list_skills():
    """列出所有可用 Skills.

    The skill list is derived from the single source of truth in
    agents_memory/testing/a2a_skills_contract.py (get_demo_a2a_skills) rather
    than hardcoded here, so there is exactly one place to edit when the A2A
    action set changes.
    """
    return {
        "agent_id": agent_state.agent_id,
        "skills": get_demo_a2a_skills(),
    }


@app.get("/")
async def root():
    """根端点"""
    return {
        "agent_id": AGENT_ID,
        "agent_name": AGENT_NAME,
        "message": f"我是 {AGENT_NAME}，用于多智能体测试",
        "endpoints": {
            "health": "GET /health",
            "chat": "POST /chat (X-Agent-API-Key: this agent's own key)",
            "a2a_call": "POST /a2a/call",
            "a2a_ask": "POST /a2a/ask",
            "a2a_agents": "GET /a2a/agents",
            "a2a_skills": "GET /a2a/skills",
        },
    }


# ============== 启动事件 ==============


@app.on_event("startup")
async def startup():
    """启动时初始化"""
    logger.info("=" * 60)
    logger.info(f"{AGENT_NAME} Agent starting...")
    logger.info(f"Agent ID: {AGENT_ID}")
    logger.info(f"Known agents: {list(agent_state.other_agents.keys())}")
    logger.info(f"Capabilities: {agent_state.capabilities}")
    logger.info("=" * 60)


@app.on_event("shutdown")
async def shutdown():
    """关闭时清理"""
    logger.info(f"{AGENT_NAME} Agent shutting down...")


# ============== 主程序入口 ==============

if __name__ == "__main__":
    port = int(os.getenv("AGENT_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level=LOG_LEVEL.lower())
