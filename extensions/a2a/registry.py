"""
Agent Registry - Agent 注册中心

基于配置文件的服务发现机制
"""
from typing import Dict, List, Optional
import yaml
from pathlib import Path
import os

from .models import AgentInfo


class AgentRegistry:
    """Agent 注册中心 (配置文件模式)

    从 YAML 配置文件加载 Agent 信息，提供服务发现和 ACL 检查
    """

    def __init__(
        self,
        config_path: str | Path = None,
        my_agent_id: str = None
    ):
        """初始化 Agent Registry

        Args:
            config_path: 配置文件路径，默认为 config/agents.yaml
            my_agent_id: 当前 Agent 的 ID，用于识别自己
        """
        if config_path is None:
            # 尝试从环境变量获取，否则使用默认路径
            config_path = os.getenv("A2A_CONFIG_PATH", "config/agents.yaml")

        self.config_path = Path(config_path)
        self.agents: Dict[str, AgentInfo] = {}
        self.acl: Dict[str, List[str]] = {}
        self.my_agent_id: Optional[str] = my_agent_id or os.getenv("A2A_AGENT_ID")
        self._load_config()

    def _load_config(self):
        """加载配置文件"""
        if not self.config_path.exists():
            # 配置文件不存在，使用空配置
            self.agents = {}
            self.acl = {}
            return

        try:
            with open(self.config_path, encoding="utf-8") as f:
                config = yaml.safe_load(f)

            # 加载 Agent 信息
            agents_config = config.get("agents", {})
            for agent_id, agent_config in agents_config.items():
                self.agents[agent_id] = AgentInfo(**agent_config)

            # 加载 ACL 配置
            self.acl = config.get("acl", {})
        except Exception as e:
            raise RuntimeError(f"Failed to load agent config from {self.config_path}: {e}")

    def get(self, agent_id: str) -> Optional[AgentInfo]:
        """获取 Agent 信息

        Args:
            agent_id: Agent ID

        Returns:
            AgentInfo 或 None
        """
        return self.agents.get(agent_id)

    def get_my_info(self) -> Optional[AgentInfo]:
        """获取当前 Agent 的信息"""
        if self.my_agent_id:
            return self.get(self.my_agent_id)
        return None

    def list_all(self) -> Dict[str, AgentInfo]:
        """列出所有已注册的 Agent

        Returns:
            Agent ID -> AgentInfo 的字典
        """
        return self.agents.copy()

    def can_call(self, caller: str, callee: str) -> bool:
        """检查 caller 是否可以调用 callee

        Args:
            caller: 调用方 Agent ID
            callee: 被调用方 Agent ID

        Returns:
            是否允许调用
        """
        allowed = self.acl.get(caller, [])
        return callee in allowed or "*" in allowed

    def find_by_capability(self, capability: str) -> List[str]:
        """根据能力查找 Agent

        Args:
            capability: 能力名称

        Returns:
            拥有该能力的 Agent ID 列表
        """
        return [
            agent_id
            for agent_id, info in self.agents.items()
            if capability in info.capabilities
        ]

    def reload(self):
        """重新加载配置文件"""
        self._load_config()

    def get_my_agent_id(self) -> Optional[str]:
        """获取当前 Agent 的 ID"""
        return self.my_agent_id

    @property
    def agent_count(self) -> int:
        """返回已注册的 Agent 数量"""
        return len(self.agents)

    def __repr__(self) -> str:
        return f"AgentRegistry(agents={list(self.agents.keys())}, my_agent_id={self.my_agent_id})"
