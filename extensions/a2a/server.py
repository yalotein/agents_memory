"""
A2A Server - 处理来自其他 Agent 的 A2A 调用

提供 /a2a/call 端点供其他 Agent 调用
"""
from fastapi import FastAPI, Header, HTTPException, Request
from typing import Optional, Callable, Dict, Any
import os
import logging

from .models import A2ARequest, A2AResponse, A2AErrorCode
from .registry import AgentRegistry

logger = logging.getLogger(__name__)

# 创建 FastAPI 应用
app = FastAPI(
    title="A2A Server",
    description="Agent-to-Agent 通信服务",
    version="0.1.0"
)

# 全局注册表实例
_registry: Optional[AgentRegistry] = None

# 请求处理器映射
_handlers: Dict[str, Callable] = {}


def init_registry(config_path: str = None, my_agent_id: str = None) -> AgentRegistry:
    """初始化 Agent Registry

    Args:
        config_path: 配置文件路径
        my_agent_id: 当前 Agent 的 ID

    Returns:
        AgentRegistry 实例
    """
    global _registry
    _registry = AgentRegistry(config_path=config_path, my_agent_id=my_agent_id)
    return _registry


def get_registry() -> AgentRegistry:
    """获取 Agent Registry 实例"""
    if _registry is None:
        # 如果没有初始化，使用默认配置
        _registry = AgentRegistry()
    return _registry


def register_handler(action: str, handler: Callable):
    """注册 A2A 动作处理器

    Args:
        action: 动作名称 (如 'query_knowledge')
        handler: 处理函数，签名为 async def handler(request: A2ARequest) -> Dict[str, Any]
    """
    _handlers[action] = handler
    logger.info(f"Registered A2A handler for action: {action}")


def unregister_handler(action: str):
    """注销 A2A 动作处理器"""
    if action in _handlers:
        del _handlers[action]
        logger.info(f"Unregistered A2A handler for action: {action}")


def _verify_agent_api_key(caller_agent: str, api_key: str) -> bool:
    """验证 Agent API Key

    Args:
        caller_agent: 调用方 Agent ID
        api_key: API Key

    Returns:
        是否验证通过
    """
    registry = get_registry()
    caller_info = registry.get(caller_agent)

    if caller_info is None:
        return False

    return caller_info.api_key == api_key


async def _handle_a2a_request(request: A2ARequest) -> Dict[str, Any]:
    """处理 A2A 请求

    Args:
        request: A2A 请求

    Returns:
        处理结果数据

    Raises:
        HTTPException: 处理失败时抛出
    """
    action = request.action

    if action not in _handlers:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown action: {action}. Available actions: {list(_handlers.keys())}"
        )

    handler = _handlers[action]
    try:
        result = await handler(request)
        return result
    except Exception as e:
        logger.error(f"Error handling A2A request: {e}", exc_info=True)
        raise


@app.get("/health")
async def health_check():
    """健康检查端点"""
    registry = get_registry()
    my_info = registry.get_my_info()

    return {
        "status": "healthy",
        "agent_id": registry.my_agent_id,
        "agent_name": my_info.name if my_info else None,
        "registered_handlers": list(_handlers.keys()),
        "known_agents": list(registry.agents.keys())
    }


@app.get("/a2a/actions")
async def list_actions():
    """列出所有可用的 A2A 动作"""
    return {
        "actions": list(_handlers.keys())
    }


@app.post("/a2a/call")
async def a2a_call(
    request: A2ARequest,
    agent_api_key: str = Header(..., alias="X-Agent-API-Key", description="调用方 Agent 的 API Key"),
    request_id: str = Header(..., alias="X-Request-ID", description="请求 ID"),
    caller_agent: str = Header(..., alias="X-Caller-Agent", description="调用方 Agent ID"),
    trace_id: Optional[str] = Header(None, alias="X-Trace-ID", description="分布式追踪 ID"),
):
    """处理来自其他 Agent 的 A2A 调用

    请求头:
        X-Agent-API-Key: 调用方 Agent 的 API Key
        X-Request-ID: 请求唯一标识符
        X-Caller-Agent: 调用方 Agent ID
        X-Trace-ID: (可选) 分布式追踪 ID

    请求体:
        agent_type: 目标 Agent 类型
        action: 要执行的动作
        params: 动作参数
        context: 上下文信息

    响应:
        request_id: 请求 ID
        status: 状态 (success/failed)
        data: 返回数据
        error: 错误信息
        trace_id: 追踪 ID
    """
    registry = get_registry()

    # 1. 验证 API Key
    if not _verify_agent_api_key(caller_agent, agent_api_key):
        logger.warning(f"Invalid A2A API Key from {caller_agent}")
        raise HTTPException(
            status_code=A2AErrorCode.UNAUTHORIZED,
            detail="Invalid API Key"
        )

    # 2. 检查 ACL
    if not registry.can_call(caller_agent, request.agent_type):
        logger.warning(f"ACL denied: {caller_agent} -> {request.agent_type}")
        raise HTTPException(
            status_code=A2AErrorCode.FORBIDDEN,
            detail=f"Agent {caller_agent} is not allowed to call {request.agent_type}"
        )

    # 3. 记录调用
    logger.info(
        f"A2A call: {caller_agent} -> {request.agent_type} action={request.action} request_id={request_id}"
    )

    # 4. 处理请求
    try:
        result = await _handle_a2a_request(request)
        return A2AResponse(
            request_id=request_id,
            status="success",
            data=result,
            trace_id=trace_id,
        )
    except HTTPException:
        # 重新抛出 HTTP 异常
        raise
    except Exception as e:
        logger.error(f"A2A call failed: {e}", exc_info=True)
        return A2AResponse(
            request_id=request_id,
            status="failed",
            error=str(e),
            trace_id=trace_id,
        )


# 启动时的日志
@app.on_event("startup")
async def startup_event():
    """应用启动时的初始化"""
    logger.info("A2A Server starting up...")
    registry = get_registry()
    logger.info(f"Loaded {registry.agent_count} agents from config")
    logger.info(f"My Agent ID: {registry.my_agent_id}")


@app.on_event("shutdown")
async def shutdown_event():
    """应用关闭时的清理"""
    logger.info("A2A Server shutting down...")
