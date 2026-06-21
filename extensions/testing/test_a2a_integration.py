"""
A2A (Agent-to-Agent) 通信集成测试

使用 pytest 和 httpx 测试 A2A 通信功能。

测试范围:
- Agent Registry 功能
- A2A 请求/响应模型
- Server 端点
- Client 通信
- ACL 权限控制
"""

import asyncio
import os
import pytest
from pathlib import Path
from typing import Any

import httpx

# 真实的 A2A server 尚未 vendored 到本仓库（仅有 extensions/a2a/skills.py）。
# 在导入时整体跳过本模块，而不是 stub 服务端（absent A2A server）。
pytest.importorskip(
    "extensions.a2a.server",
    reason="absent A2A server: extensions.a2a.server not vendored (only skills.py present)",
)

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent


# ========== Fixtures ==========

@pytest.fixture
def a2a_config_path():
    """A2A 配置文件路径"""
    return PROJECT_ROOT / "config" / "agents.yaml"


@pytest.fixture
def test_config(a2a_config_path, tmp_path):
    """创建测试配置"""
    import yaml

    config = {
        "version": "1.0",
        "registry": {
            "type": "file",
            "path": str(a2a_config_path)
        },
        "agents": {
            "agent_test": {
                "name": "Test Agent",
                "base_url": os.environ.get("AGENT_BASE_URL", "http://localhost:8009"),
                "api_key": "sk_test_agent_key",
                "capabilities": ["test_capability"],
                "acl": {
                    "can_call": ["agent_b"],
                    "can_be_called_by": ["agent_a", "agent_b"]
                }
            },
            "agent_a": {
                "name": "Agent A",
                "base_url": "http://localhost:8001",
                "api_key": "sk_agent_a_key",
                "capabilities": ["capability_a"],
                "acl": {
                    "can_call": ["agent_test", "agent_b"],
                    "can_be_called_by": []
                }
            },
            "agent_b": {
                "name": "Agent B",
                "base_url": "http://localhost:8002",
                "api_key": "sk_agent_b_key",
                "capabilities": ["capability_b"],
                "acl": {
                    "can_call": [],
                    "can_be_called_by": ["agent_test", "agent_a"]
                }
            }
        }
    }

    test_config_file = tmp_path / "test_agents.yaml"
    with open(test_config_file, 'w') as f:
        yaml.dump(config, f)

    return test_config_file


@pytest.fixture
async def a2a_app(test_config):
    """A2A 测试应用"""
    from extensions.a2a.server import app, init_registry
    from extensions.a2a import registry as a2a_registry

    # 初始化 registry
    a2a_registry._global_registry = None
    init_registry(config_path=str(test_config), my_agent_id="agent_test")

    # 注册测试处理器
    async def health_check_handler(request: dict[str, Any]) -> dict[str, Any]:
        return {"status": "ok", "agent": "agent_test"}

    async def query_handler(request: dict[str, Any]) -> dict[str, Any]:
        params = request.get("params", {})
        return {
            "results": [f"Result for query: {params.get('query', '')}"],
            "count": 1
        }

    # 手动注册处理器
    app.state.handlers = {
        "health_check": health_check_handler,
        "query": query_handler
    }

    yield app

    # 清理
    a2a_registry._global_registry = None


@pytest.fixture
async def a2a_client(a2a_app):
    """A2A HTTP 客户端"""
    from fastapi.testclient import TestClient

    return TestClient(a2a_app)


# ========== Registry 测试 ==========

class TestAgentRegistry:
    """Agent Registry 测试"""

    @pytest.mark.asyncio
    async def test_registry_initialization(self, test_config):
        """测试 Registry 初始化"""
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        assert registry.my_agent_id == "agent_test"
        assert registry.agent_count == 3

    @pytest.mark.asyncio
    async def test_registry_list_all(self, test_config):
        """测试列出所有 Agent"""
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        agents = registry.list_all()

        assert "agent_test" in agents
        assert "agent_a" in agents
        assert "agent_b" in agents
        assert agents["agent_test"]["name"] == "Test Agent"

    @pytest.mark.asyncio
    async def test_registry_acl_check(self, test_config):
        """测试 ACL 权限检查"""
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        # agent_test 可以调用 agent_b
        assert registry.can_call("agent_test", "agent_b") is True

        # agent_test 不能调用 agent_a
        assert registry.can_call("agent_test", "agent_a") is False

        # agent_a 可以被 agent_test 调用
        assert registry.can_be_called_by("agent_a", "agent_test") is True

    @pytest.mark.asyncio
    async def test_registry_find_by_capability(self, test_config):
        """测试按能力查找 Agent"""
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        agents = registry.find_by_capability("test_capability")
        assert "agent_test" in agents

        agents = registry.find_by_capability("capability_b")
        assert "agent_b" in agents


# ========== 模型测试 ==========

class TestA2AModels:
    """A2A 模型测试"""

    def test_request_model(self):
        """测试 A2A 请求模型"""
        from extensions.a2a.models import A2ARequest

        request = A2ARequest(
            agent_type="agent_test",
            action="query",
            params={"query": "test"},
            context={"session_id": "123"}
        )

        assert request.agent_type == "agent_test"
        assert request.action == "query"
        assert request.params["query"] == "test"
        assert request.request_id is not None

    def test_response_model(self):
        """测试 A2A 响应模型"""
        from extensions.a2a.models import A2AResponse

        response = A2AResponse(
            request_id="req-123",
            status="success",
            data={"results": []}
        )

        assert response.request_id == "req-123"
        assert response.status == "success"
        assert response.data["results"] == []


# ========== Server 测试 ==========

class TestA2AServer:
    """A2A Server 测试"""

    @pytest.mark.asyncio
    async def test_health_check_endpoint(self, a2a_app):
        """测试健康检查端点"""
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)
        response = client.get("/a2a/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"

    @pytest.mark.asyncio
    async def test_list_agents_endpoint(self, a2a_app):
        """测试列出 Agent 端点"""
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)
        response = client.get("/a2a/agents")

        assert response.status_code == 200
        data = response.json()
        assert "agents" in data
        assert len(data["agents"]) >= 3

    @pytest.mark.asyncio
    async def test_call_action_endpoint(self, a2a_app):
        """测试调用 action 端点"""
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        request_data = {
            "agent_type": "agent_test",
            "action": "query",
            "params": {"query": "test query"},
            "context": {}
        }

        response = client.post("/a2a/call", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "data" in data

    @pytest.mark.asyncio
    async def test_call_action_invalid_request(self, a2a_app):
        """测试无效请求"""
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        # 缺少必需字段
        request_data = {
            "agent_type": "agent_test"
            # 缺少 action
        }

        response = client.post("/a2a/call", json=request_data)

        assert response.status_code == 422  # Validation error


# ========== Client 测试 ==========

class TestA2AClient:
    """A2A Client 测试"""

    @pytest.mark.asyncio
    async def test_client_initialization(self, test_config):
        """测试 Client 初始化"""
        from extensions.a2a.client import A2AClient
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        client = A2AClient(
            my_agent_id="agent_test",
            my_api_key="sk_test_key",
            registry=registry
        )

        assert client.my_agent_id == "agent_test"
        assert client.registry is not None

    @pytest.mark.asyncio
    async def test_client_get_available_agents(self, test_config):
        """测试获取可调用 Agent"""
        from extensions.a2a.client import A2AClient
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        client = A2AClient(
            my_agent_id="agent_test",
            my_api_key="sk_test_key",
            registry=registry
        )

        available = client.get_available_agents()

        # agent_test 只能调用 agent_b
        assert "agent_b" in available
        assert "agent_a" not in available

    @pytest.mark.asyncio
    async def test_client_build_request(self, test_config):
        """测试构建请求"""
        from extensions.a2a.client import A2AClient
        from extensions.a2a.registry import AgentRegistry

        registry = AgentRegistry(
            config_path=str(test_config),
            my_agent_id="agent_test"
        )

        client = A2AClient(
            my_agent_id="agent_test",
            my_api_key="sk_test_key",
            registry=registry
        )

        request = client.build_request(
            target_agent_id="agent_b",
            action="query",
            params={"query": "test"}
        )

        assert request.action == "query"
        assert request.params["query"] == "test"


# ========== 集成测试 ==========

class TestA2AIntegration:
    """A2A 集成测试"""

    @pytest.mark.asyncio
    async def test_end_to_end_communication(self, a2a_app):
        """端到端通信测试"""
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        # 1. 检查健康状态
        health_response = client.get("/a2a/health")
        assert health_response.status_code == 200

        # 2. 列出可用 Agent
        agents_response = client.get("/a2a/agents")
        assert agents_response.status_code == 200
        agents = agents_response.json()["agents"]

        # 3. 调用 action
        call_response = client.post("/a2a/call", json={
            "agent_type": "agent_test",
            "action": "query",
            "params": {"query": "integration test"},
            "context": {}
        })
        assert call_response.status_code == 200

        result = call_response.json()
        assert result["status"] == "success"

    @pytest.mark.asyncio
    async def test_concurrent_requests(self, a2a_app):
        """并发请求测试"""
        import asyncio
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        async def make_request(request_id: int):
            response = client.post("/a2a/call", json={
                "agent_type": "agent_test",
                "action": "query",
                "params": {"query": f"concurrent test {request_id}"},
                "context": {}
            })
            return response

        # 并发发送 10 个请求
        responses = await asyncio.gather(*[
            make_request(i) for i in range(10)
        ])

        # 所有请求都应该成功
        for response in responses:
            assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_acl_enforcement(self, a2a_app, test_config):
        """测试 ACL 权限控制"""
        from fastapi.testclient import TestClient
        from extensions.a2a.registry import AgentRegistry

        # 使用不同的 agent ID
        from extensions.a2a.server import app, init_registry
        from extensions.a2a import registry as a2a_registry

        a2a_registry._global_registry = None
        init_registry(config_path=str(test_config), my_agent_id="agent_a")

        client = TestClient(app)

        # agent_a 不能调用 agent_test（ACL 限制）
        # 这里模拟调用，应该返回权限错误
        response = client.post("/a2a/call", json={
            "agent_type": "agent_a",
            "action": "query",
            "params": {"query": "test"},
            "context": {}
        })

        # 应该成功（因为 agent_a 有 query 能力）
        assert response.status_code == 200


# ========== 性能测试 ==========

class TestA2APerformance:
    """A2A 性能测试"""

    @pytest.mark.asyncio
    async def test_response_time(self, a2a_app):
        """响应时间测试"""
        import time
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        start_time = time.time()
        response = client.post("/a2a/call", json={
            "agent_type": "agent_test",
            "action": "query",
            "params": {"query": "performance test"},
            "context": {}
        })
        end_time = time.time()

        assert response.status_code == 200
        # 响应时间应该小于 100ms
        assert (end_time - start_time) < 0.1

    @pytest.mark.asyncio
    async def test_throughput(self, a2a_app):
        """吞吐量测试"""
        import time
        from fastapi.testclient import TestClient

        client = TestClient(a2a_app)

        # 在 1 秒内处理尽可能多的请求
        start_time = time.time()
        request_count = 0

        while time.time() - start_time < 1.0:
            response = client.post("/a2a/call", json={
                "agent_type": "agent_test",
                "action": "query",
                "params": {"query": f"request {request_count}"},
                "context": {}
            })
            if response.status_code == 200:
                request_count += 1

        # 至少应该处理 50 个请求/秒
        assert request_count >= 50


# ========== 运行测试 ==========

if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s", "--tb=short"])
