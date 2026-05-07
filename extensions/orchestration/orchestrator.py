"""
Multi-Agent Orchestrator - 简洁版本

核心功能：
1. 识别请求来源（系统 + 用户）
2. 记录请求追踪
3. 路由到合适的 Agent
4. 返回结果

基于你现有的 EnhancedTrueAgent (RAGFlow Agent) 扩展。
"""

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


# ============================================================================
# 数据模型
# ============================================================================

class RequestContext(BaseModel):
    """请求上下文 - 记录请求的来源和身份信息"""

    # 请求 ID
    request_id: str = Field(default_factory=lambda: str(uuid4()))

    # 来源信息
    source_system: str  # 调用的系统标识，如 "system_a", "external_api"
    source_type: str = "api"  # "api", "web", "another_agent"

    # 用户信息
    user_id: Optional[str] = None  # 从 JWT 解析
    session_id: Optional[str] = None  # 会话 ID

    # 回调信息
    callback_url: Optional[str] = None  # 完成后回调的 URL
    callback_method: str = "POST"  # 回调 HTTP 方法

    # 时间戳
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # 元数据
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentRequest(BaseModel):
    """统一的 Agent 请求格式"""

    context: RequestContext
    agent_type: str  # 目标 Agent 类型，如 "ragflow", "agent_b", "agent_c"
    task: dict[str, Any]  # Agent 具体的任务参数


class AgentResponse(BaseModel):
    """统一的 Agent 响应格式"""

    request_id: str
    agent_type: str
    status: str  # "success", "failed", "pending"

    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None

    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ============================================================================
# Agent 接口定义
# ============================================================================

class BaseAgent:
    """
    所有 Agent 必须实现的基类接口

    你现有的 RAGFlow Agent 需要包装成这个接口。
    """

    agent_type: str = "base"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """
        处理请求

        Args:
            request: Agent 请求

        Returns:
            Agent 响应
        """
        raise NotImplementedError


# ============================================================================
# 请求追踪器
# ============================================================================

class RequestTracker:
    """
    请求追踪器 - 记录所有请求到数据库
    """

    def __init__(self, supabase_client=None):
        self.supabase = supabase_client

    async def track_start(self, request: AgentRequest) -> bool:
        """记录请求开始"""
        if not self.supabase:
            return False

        try:
            self.supabase.table("agent_requests").insert({
                "request_id": request.context.request_id,
                "source_system": request.context.source_system,
                "source_type": request.context.source_type,
                "user_id": request.context.user_id,
                "session_id": request.context.session_id,
                "agent_type": request.agent_type,
                "status": "processing",
                "started_at": request.context.created_at.isoformat(),
                "callback_url": request.context.callback_url,
                "task": request.context.metadata,
            }).execute()
            return True
        except Exception as e:
            logging.error(f"追踪失败: {e}")
            return False

    async def track_complete(self, response: AgentResponse) -> bool:
        """记录请求完成"""
        if not self.supabase:
            return False

        try:
            self.supabase.table("agent_requests").update({
                "status": response.status,
                "completed_at": response.completed_at.isoformat(),
                "result": response.result,
                "error": response.error,
            }).eq("request_id", response.request_id).execute()
            return True
        except Exception as e:
            logging.error(f"追踪失败: {e}")
            return False


# ============================================================================
# Agent 注册表
# ============================================================================

class AgentRegistry:
    """
    Agent 注册表 - 管理所有可用的 Agent

    用法:
        registry = AgentRegistry()
        registry.register("ragflow", ragflow_agent)
        agent = registry.get("ragflow")
    """

    def __init__(self):
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent_type: str, agent: BaseAgent):
        """注册一个 Agent"""
        self._agents[agent_type] = agent
        logging.info(f"注册 Agent: {agent_type} -> {agent.__class__.__name__}")

    def get(self, agent_type: str) -> BaseAgent:
        """获取 Agent"""
        if agent_type not in self._agents:
            available = list(self._agents.keys())
            raise ValueError(f"未知的 Agent 类型: {agent_type}. 可用: {available}")
        return self._agents[agent_type]

    def list_agents(self) -> list[str]:
        """列出所有已注册的 Agent"""
        return list(self._agents.keys())


# ============================================================================
# Orchestrator - 核心编排器
# ============================================================================

class Orchestrator:
    """
    Multi-Agent Orchestrator - 核心编排器

    职责:
    1. 解析请求来源（从 Header/Metadata）
    2. 记录请求追踪
    3. 路由到正确的 Agent
    4. 处理响应（回调/返回）
    """

    def __init__(self, tracker: Optional[RequestTracker] = None):
        self.registry = AgentRegistry()
        self.tracker = tracker or RequestTracker()

    def register_agent(self, agent_type: str, agent: BaseAgent):
        """注册一个 Agent"""
        self.registry.register(agent_type, agent)

    async def process(self, request: AgentRequest) -> AgentResponse:
        """
        处理请求

        Args:
            request: Agent 请求

        Returns:
            Agent 响应
        """
        request_id = request.context.request_id

        # 1. 记录请求开始
        await self.tracker.track_start(request)

        logging.info(
            f"[{request_id}] 请求: {request.context.source_system} -> {request.agent_type}"
        )

        try:
            # 2. 获取目标 Agent
            agent = self.registry.get(request.agent_type)

            # 3. 调用 Agent 处理
            response = await agent.process(request)

            # 4. 记录完成
            await self.tracker.track_complete(response)

            # 5. 处理回调（如果有）
            if request.context.callback_url:
                await self._send_callback(request.context.callback_url, response)

            return response

        except Exception as e:
            logging.error(f"[{request_id}] 处理失败: {e}")
            error_response = AgentResponse(
                request_id=request_id,
                agent_type=request.agent_type,
                status="failed",
                error=str(e),
            )
            await self.tracker.track_complete(error_response)
            return error_response

    async def _send_callback(self, callback_url: str, response: AgentResponse):
        """发送回调"""
        import httpx

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    callback_url,
                    json=response.model_dump(),
                    headers={"Content-Type": "application/json"},
                )
                logging.info(f"回调成功: {callback_url}")
        except Exception as e:
            logging.error(f"回调失败: {e}")


# ============================================================================
# RAGFlow Agent 包装器
# ============================================================================

class RAGFlowAgentWrapper(BaseAgent):
    """
    RAGFlow Agent 包装器

    将你现有的 EnhancedTrueAgent 包装成 BaseAgent 接口。
    """

    agent_type: str = "ragflow"

    def __init__(self, enhanced_agent, supabase_memory):
        """
        Args:
            enhanced_agent: 你的 EnhancedTrueAgent 实例
            supabase_memory: 你的 SupabaseRlsMemory 实例
        """
        self.enhanced_agent = enhanced_agent
        self.memory = supabase_memory

    async def process(self, request: AgentRequest) -> AgentResponse:
        """处理 RAGFlow 请求"""
        task = request.task
        message = task.get("message", "")
        jwt = task.get("jwt", "")
        session_id = request.context.session_id
        history_limit = task.get("history_limit", 20)
        debug = task.get("debug", False)

        if not message:
            return AgentResponse(
                request_id=request.context.request_id,
                agent_type=self.agent_type,
                status="failed",
                error="message 参数不能为空",
            )

        try:
            # 调用你现有的 Agent
            result = await self.enhanced_agent.run_agent_turn(
                jwt=jwt,
                session_id=session_id,
                message=message,
                history_limit=history_limit,
                debug=debug,
            )

            return AgentResponse(
                request_id=request.context.request_id,
                agent_type=self.agent_type,
                status="success",
                result={
                    "answer": result.get("answer", ""),
                    "session_id": result.get("session_id"),
                    "cache_hit": result.get("cache_hit", False),
                    "optimization": result.get("optimization", {}),
                    "debug": result.get("trace") if debug else None,
                },
            )

        except Exception as e:
            logging.error(f"RAGFlow Agent 处理失败: {e}")
            return AgentResponse(
                request_id=request.context.request_id,
                agent_type=self.agent_type,
                status="failed",
                error=str(e),
            )


# ============================================================================
# 其他 Agent 示例（供参考）
# ============================================================================

class AgentBWrapper(BaseAgent):
    """
    Agent B 包装器示例

    你可以参考这个实现其他 Agent。
    """

    agent_type: str = "agent_b"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """处理 Agent B 请求"""
        # 实现你的 Agent B 逻辑
        task = request.task

        # ... 处理逻辑 ...

        return AgentResponse(
            request_id=request.context.request_id,
            agent_type=self.agent_type,
            status="success",
            result={"message": "Agent B 处理完成"},
        )


class AgentCWrapper(BaseAgent):
    """Agent C 包装器示例"""

    agent_type: str = "agent_c"

    async def process(self, request: AgentRequest) -> AgentResponse:
        """处理 Agent C 请求"""
        # 实现你的 Agent C 逻辑
        return AgentResponse(
            request_id=request.context.request_id,
            agent_type=self.agent_type,
            status="success",
            result={"message": "Agent C 处理完成"},
        )
