"""
Demo Agent - 用于真实多智能体测试的轻量级 Agent

这是一个简化版的 Agent 实现，用于测试 A2A 通信和记忆层功能。
"""
import os
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import httpx
import yaml

# ============== 配置 ==============

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    level=LOG_LEVEL,
    format='[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

AGENT_ID = os.getenv("AGENT_ID", "agent_demo")
AGENT_NAME = os.getenv("AGENT_NAME", "Demo")
A2A_API_KEY = os.getenv("A2A_API_KEY", "sk_test_key")
A2A_CONFIG_PATH = os.getenv("A2A_CONFIG_PATH", "/app/config/test_agents.yaml")

# ============== 数据模型 ==============

class Message(BaseModel):
    """聊天消息"""
    role: str
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class A2ARequest(BaseModel):
    """A2A 请求"""
    agent_type: str
    action: str
    params: Dict[str, Any] = Field(default_factory=dict)
    context: Dict[str, Any] = Field(default_factory=dict)
    request_id: Optional[str] = None

class A2AResponse(BaseModel):
    """A2A 响应"""
    request_id: str
    status: str  # "success" or "failed"
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    trace_id: Optional[str] = None
    agent_id: str = AGENT_ID
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ChatRequest(BaseModel):
    """聊天请求"""
    message: str
    session_id: Optional[str] = None
    user_id: Optional[str] = None

class ChatResponse(BaseModel):
    """聊天响应"""
    reply: str
    agent_id: str = AGENT_ID
    agent_name: str = AGENT_NAME
    session_id: Optional[str] = None
    trace_id: Optional[str] = None

# ============== Agent 状态管理 ==============

class AgentState:
    """Agent 状态管理"""

    def __init__(self):
        self.agent_id = AGENT_ID
        self.agent_name = AGENT_NAME
        self.capabilities = []
        self.memory: Dict[str, list[Message]] = {}  # session_id -> messages
        self.other_agents: Dict[str, Dict[str, Any]] = {}
        self._load_config()

    def _load_config(self):
        """加载 A2A 配置"""
        try:
            with open(A2A_CONFIG_PATH) as f:
                config = yaml.safe_load(f)

            agents = config.get("agents", {})

            # 加载自己的配置
            my_config = agents.get(self.agent_id, {})
            self.capabilities = my_config.get("capabilities", [])

            # 加载其他 Agent 的配置
            for agent_id, agent_config in agents.items():
                if agent_id != self.agent_id:
                    host = agent_config.get("host", agent_id)
                    port = agent_config.get("port", 8000)
                    self.other_agents[agent_id] = {
                        "name": agent_config.get("name", agent_id),
                        "base_url": f"http://{host}:{port}",
                        "capabilities": agent_config.get("capabilities", [])
                    }

            logger.info(f"Loaded config: {len(self.other_agents)} other agents")
        except Exception as e:
            logger.warning(f"Failed to load config: {e}")

    def add_message(self, session_id: str, role: str, content: str):
        """添加消息到记忆"""
        if session_id not in self.memory:
            self.memory[session_id] = []
        self.memory[session_id].append(Message(role=role, content=content))

    def get_messages(self, session_id: str) -> list[Message]:
        """获取会话消息"""
        return self.memory.get(session_id, [])

    def get_context_str(self, session_id: str) -> str:
        """获取上下文字符串"""
        messages = self.get_messages(session_id)
        if not messages:
            return ""
        return "\n".join([f"{m.role}: {m.content}" for m in messages[-5:]])

agent_state = AgentState()

# ============== A2A 客户端 ==============

class A2AClient:
    """A2A 客户端"""

    def __init__(self):
        self.timeout = 30.0

    async def call(
        self,
        target_agent: str,
        action: str,
        params: Dict[str, Any],
        trace_id: Optional[str] = None
    ) -> A2AResponse:
        """调用另一个 Agent"""
        if target_agent not in agent_state.other_agents:
            return A2AResponse(
                request_id="unknown",
                status="failed",
                error=f"Unknown agent: {target_agent}"
            )

        target_info = agent_state.other_agents[target_agent]
        url = f"{target_info['base_url']}/a2a/call"

        request = A2ARequest(
            agent_type=target_agent,
            action=action,
            params=params
        )

        headers = {
            "X-Agent-API-Key": A2A_API_KEY,
            "X-Request-ID": request.request_id or "unknown",
            "X-Caller-Agent": AGENT_ID,
        }
        if trace_id:
            headers["X-Trace-ID"] = trace_id

        logger.info(f"[A2A] {AGENT_ID} -> {target_agent}: action={action}")

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    url,
                    json=request.model_dump(),
                    headers=headers
                )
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
                trace_id=trace_id
            )

a2a_client = A2AClient()

# ============== FastAPI 应用 ==============

app = FastAPI(
    title=f"{AGENT_NAME} Agent",
    description="Demo Agent for multi-agent testing",
    version="1.0.0"
)

# ============== 处理器逻辑 ==============

async def process_message(message: str, session_id: str, trace_id: Optional[str] = None) -> str:
    """处理消息并生成回复"""
    # 添加到记忆
    agent_state.add_message(session_id, "user", message)

    # 获取上下文
    context = agent_state.get_context_str(session_id)

    # 简单的回复逻辑（实际应用中会调用 LLM）
    reply = _generate_reply(message, context)

    # 添加回复到记忆
    agent_state.add_message(session_id, AGENT_NAME, reply)

    return reply

def _generate_reply(message: str, context: str) -> str:
    """生成回复（简化版）"""
    message_lower = message.lower()

    # 问候
    if any(word in message_lower for word in ["你好", "hello", "hi"]):
        return f"你好！我是 {AGENT_NAME}，很高兴为你服务。"

    # 询问其他 Agent
    if "beta" in message_lower and "怎么" in message_lower:
        return f"让我来询问 Beta 这个问题..."
    if "gamma" in message_lower and "怎么" in message_lower:
        return f"让我来询问 Gamma 这个问题..."

    # 技术讨论
    if "多智能体" in message or "a2a" in message_lower:
        return f"关于多智能体系统，我认为需要考虑：1. A2A 通信协议 2. 服务发现 3. 记忆管理。"

    if "orchestrator" in message_lower:
        return f"Orchestrator 模式适合统一路由入口，但 A2A 直连延迟更低。"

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
        "sessions": len(agent_state.memory)
    }

@app.post("/chat")
async def chat(request: ChatRequest) -> ChatResponse:
    """聊天端点"""
    import uuid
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
            trace_id=trace_id
        )

        if result.status == "success" and result.data:
            reply = result.data.get("reply", "抱歉，没有收到回复。")
        else:
            reply = f"抱歉，联系 {target_agent} 失败：{result.error}"
    else:
        # 本地处理
        reply = await process_message(request.message, session_id, trace_id)

    return ChatResponse(
        reply=reply,
        session_id=session_id,
        trace_id=trace_id
    )

@app.post("/a2a/call")
async def a2a_call(
    request: A2ARequest,
    agent_api_key: str = Header(..., alias="X-Agent-API-Key"),
    request_id: str = Header(..., alias="X-Request-ID"),
    caller_agent: str = Header(..., alias="X-Caller-Agent"),
    trace_id: Optional[str] = Header(None, alias="X-Trace-ID"),
):
    """A2A 调用端点"""
    logger.info(f"[A2A In] {caller_agent} -> {AGENT_ID}: action={request.action}")

    # 简单的 API Key 验证
    if not agent_api_key.startswith("sk_a2a_"):
        raise HTTPException(status_code=401, detail="Invalid API Key")

    try:
        if request.action == "health_check":
            data = {
                "status": "healthy",
                "agent_id": AGENT_ID,
                "agent_name": AGENT_NAME
            }
        elif request.action == "chat":
            message = request.params.get("message", "")
            session_id = request.params.get("session_id", "default")
            reply = await process_message(message, session_id, trace_id)
            data = {"reply": reply, "session_id": session_id}
        elif request.action == "ask_opinion":
            question = request.params.get("question", "")
            # 模拟不同 Agent 的不同观点
            if AGENT_ID == "agent_beta":
                reply = f"（{AGENT_NAME}）我认为这个问题需要考虑性能和可维护性的平衡。"
            elif AGENT_ID == "agent_gamma":
                reply = f"（{AGENT_NAME}）建议我们先用 A2A 模式，后续再考虑是否需要 Orchestrator。"
            else:
                reply = f"（{AGENT_NAME}）我觉得这个想法不错，可以继续深入讨论。"
            data = {"opinion": reply}
        elif request.action == "get_capabilities":
            data = {
                "agent_id": AGENT_ID,
                "capabilities": agent_state.capabilities
            }
        elif request.action == "list_agents":
            data = {
                "agents": list(agent_state.other_agents.keys())
            }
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

        return A2AResponse(
            request_id=request_id,
            status="success",
            data=data,
            trace_id=trace_id
        )
    except Exception as e:
        logger.error(f"[A2A] Error: {e}", exc_info=True)
        return A2AResponse(
            request_id=request_id,
            status="failed",
            error=str(e),
            trace_id=trace_id
        )

@app.get("/a2a/agents")
async def list_agents():
    """列出所有已知 Agent"""
    return {
        "my_agent_id": AGENT_ID,
        "my_agent_name": AGENT_NAME,
        "agents": agent_state.other_agents
    }

@app.get("/a2a/skills")
async def list_skills():
    """列出所有可用 Skills"""
    return {
        "agent_id": AGENT_ID,
        "skills": [
            {
                "name": "chat",
                "description": "处理聊天消息",
                "parameters": {
                    "message": "string (required)",
                    "session_id": "string (optional)"
                }
            },
            {
                "name": "ask_opinion",
                "description": "询问对某个问题的看法",
                "parameters": {
                    "question": "string (required)"
                }
            },
            {
                "name": "health_check",
                "description": "健康检查",
                "parameters": {}
            }
        ]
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
            "chat": "POST /chat",
            "a2a_call": "POST /a2a/call",
            "a2a_agents": "GET /a2a/agents",
            "a2a_skills": "GET /a2a/skills"
        }
    }

# ============== 启动事件 ==============

@app.on_event("startup")
async def startup():
    """启动时初始化"""
    logger.info(f"=" * 60)
    logger.info(f"{AGENT_NAME} Agent starting...")
    logger.info(f"Agent ID: {AGENT_ID}")
    logger.info(f"Known agents: {list(agent_state.other_agents.keys())}")
    logger.info(f"Capabilities: {agent_state.capabilities}")
    logger.info(f"=" * 60)

@app.on_event("shutdown")
async def shutdown():
    """关闭时清理"""
    logger.info(f"{AGENT_NAME} Agent shutting down...")

# ============== 主程序入口 ==============

if __name__ == "__main__":
    port = int(os.getenv("AGENT_PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level=LOG_LEVEL.lower())
