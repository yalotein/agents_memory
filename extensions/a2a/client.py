"""
A2A Client - 用于调用其他 Agent

提供简单的接口让当前 Agent 调用其他 Agent 的能力
"""
import httpx
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone

from .models import A2ARequest, A2AResponse, A2AErrorCode
from .registry import AgentRegistry

logger = logging.getLogger(__name__)


class A2AClient:
    """A2A 客户端 - 用于调用其他 Agent

    使用示例:
        registry = AgentRegistry()
        client = A2AClient(
            my_agent_id="agent_a",
            my_api_key="sk_a2a_agent_a_xxx",
            registry=registry
        )
        response = await client.call(
            target_agent="agent_b",
            action="query_knowledge",
            params={"query": "test"}
        )
    """

    def __init__(
        self,
        my_agent_id: str,
        my_api_key: str,
        registry: AgentRegistry = None,
        timeout: float = 30.0
    ):
        """初始化 A2A Client

        Args:
            my_agent_id: 当前 Agent 的 ID
            my_api_key: 当前 Agent 的 API Key
            registry: Agent Registry，如果为 None 则创建新的
            timeout: 请求超时时间（秒）
        """
        self.my_agent_id = my_agent_id
        self.my_api_key = my_api_key
        self.registry = registry or AgentRegistry()
        self.timeout = timeout

    async def call(
        self,
        target_agent: str,
        action: str,
        params: Dict[str, Any],
        context: Dict[str, Any] = None,
        trace_id: str = None
    ) -> A2AResponse:
        """调用另一个 Agent

        Args:
            target_agent: 目标 Agent ID
            action: 要执行的动作
            params: 动作参数
            context: 上下文信息
            trace_id: 分布式追踪 ID

        Returns:
            A2AResponse 响应对象

        Raises:
            ValueError: 目标 Agent 不存在
            PermissionError: 没有调用权限
            httpx.HTTPError: 网络请求失败
        """
        # 1. 获取目标 Agent 信息
        target_info = self.registry.get(target_agent)
        if not target_info:
            raise ValueError(f"Agent '{target_agent}' not found in registry")

        # 2. 检查 ACL
        if not self.registry.can_call(self.my_agent_id, target_agent):
            raise PermissionError(
                f"Agent '{self.my_agent_id}' is not allowed to call '{target_agent}'"
            )

        # 3. 构建请求
        request = A2ARequest(
            agent_type=target_agent,
            action=action,
            params=params,
            context=context or {}
        )

        # 4. 构建请求头
        headers = {
            "X-Agent-API-Key": self.my_api_key,
            "X-Request-ID": request.request_id,
            "X-Caller-Agent": self.my_agent_id,
        }
        if trace_id:
            headers["X-Trace-ID"] = trace_id

        # 5. 发送请求
        url = target_info.a2a_url
        logger.info(
            f"Calling agent: {self.my_agent_id} -> {target_agent} "
            f"action={action} request_id={request.request_id}"
        )

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    url,
                    json=request.model_dump(),
                    headers=headers
                )
                response.raise_for_status()
                result = A2AResponse(**response.json())

                logger.info(
                    f"A2A call completed: {self.my_agent_id} -> {target_agent} "
                    f"status={result.status} request_id={request.request_id}"
                )

                return result

        except httpx.HTTPStatusError as e:
            logger.error(
                f"A2A call HTTP error: {e.response.status_code} "
                f"response={e.response.text}"
            )
            # 尝试解析错误响应
            try:
                error_data = e.response.json()
                return A2AResponse(
                    request_id=request.request_id,
                    status="failed",
                    error=error_data.get("detail", str(e)),
                    trace_id=trace_id
                )
            except:
                return A2AResponse(
                    request_id=request.request_id,
                    status="failed",
                    error=f"HTTP {e.response.status_code}: {e.response.text}",
                    trace_id=trace_id
                )

        except httpx.RequestError as e:
            logger.error(f"A2A call network error: {e}")
            return A2AResponse(
                request_id=request.request_id,
                status="failed",
                error=f"Network error: {str(e)}",
                trace_id=trace_id
            )

    async def call_with_retry(
        self,
        target_agent: str,
        action: str,
        params: Dict[str, Any],
        context: Dict[str, Any] = None,
        trace_id: str = None,
        max_retries: int = 3,
        retry_delay: float = 1.0
    ) -> A2AResponse:
        """调用另一个 Agent，支持重试

        Args:
            target_agent: 目标 Agent ID
            action: 要执行的动作
            params: 动作参数
            context: 上下文信息
            trace_id: 分布式追踪 ID
            max_retries: 最大重试次数
            retry_delay: 重试延迟（秒）

        Returns:
            A2AResponse 响应对象
        """
        last_error = None

        for attempt in range(max_retries):
            try:
                return await self.call(target_agent, action, params, context, trace_id)
            except Exception as e:
                last_error = e
                if attempt < max_retries - 1:
                    logger.warning(
                        f"A2A call failed (attempt {attempt + 1}/{max_retries}): {e}, "
                        f"retrying in {retry_delay}s..."
                    )
                    import asyncio
                    await asyncio.sleep(retry_delay)
                else:
                    logger.error(f"A2A call failed after {max_retries} attempts: {e}")

        # 所有重试都失败
        return A2AResponse(
            request_id=str(params.get("request_id", "unknown")),
            status="failed",
            error=f"Failed after {max_retries} retries: {str(last_error)}",
            trace_id=trace_id
        )

    def get_available_agents(self) -> Dict[str, str]:
        """获取所有可调用的 Agent

        Returns:
            Agent ID -> Agent Name 的字典
        """
        available = {}
        for agent_id, agent_info in self.registry.agents.items():
            if self.registry.can_call(self.my_agent_id, agent_id):
                available[agent_id] = agent_info.name
        return available

    def get_agent_actions(self, agent_id: str) -> list:
        """获取 Agent 支持的动作列表

        这是一个占位方法，实际实现需要从 Agent 查询可用动作
        或者通过配置文件定义

        Args:
            agent_id: Agent ID

        Returns:
            动作列表
        """
        agent_info = self.registry.get(agent_id)
        if agent_info:
            # 可以从 capabilities 推断一些常见动作
            # 实际实现应该由 Agent 提供动作列表
            return agent_info.capabilities
        return []
