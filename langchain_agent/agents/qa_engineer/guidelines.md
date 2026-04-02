# QA Engineer - 开发指南

## 测试策略

### 测试金字塔
```
      /\
     /E2E\       10% (少量)
    /------\
   /集成测试\    30% (适量)
  /----------\
 /  单元测试  \  60% (大量)
/____________\
```

### 单元测试
```python
import pytest
from supabase_chat_history import SupabaseChatMessageHistory

@pytest.mark.asyncio
async def test_aadd_messages():
    """测试添加消息"""
    history = SupabaseChatMessageHistory("test-session", mock_supabase)

    await history.aadd_messages([HumanMessage("测试")])

    messages = await history.aget_messages()
    assert len(messages) == 1
    assert messages[0].content == "测试"

@pytest.mark.asyncio
async def test_message_order():
    """测试消息顺序"""
    history = SupabaseChatMessageHistory("test", mock_supabase)

    await history.aadd_messages([
        HumanMessage("第一条"),
        AIMessage("第二条"),
        HumanMessage("第三条")
    ])

    messages = await history.aget_messages()
    assert [m.content for m in messages] == ["第一条", "第二条", "第三条"]
```

### 集成测试
```python
@pytest.mark.asyncio
async def test_agent_with_checkpointer():
    """测试 Agent 与 Checkpointer 集成"""
    app = create_agent_graph()
    config = {"configurable": {"thread_id": "test-thread"}}

    # 第一次调用
    result1 = await app.ainvoke({
        "messages": [HumanMessage(content="你好")]
    }, config)

    # 获取 checkpoint
    state = app.get_state(config)
    assert len(state.values["messages"]) == 2

    # 第二次调用
    result2 = await app.ainvoke({
        "messages": [HumanMessage(content="我叫什么")]
    }, config)

    # 验证历史被保留
    state = app.get_state(config)
    assert len(state.values["messages"]) == 4
```

### 性能测试
```python
@pytest.mark.benchmark
def test_message_retrieval_latency(benchmark):
    """测试消息检索延迟"""
    history = SupabaseChatMessageHistory("test", supabase)
    result = benchmark(asyncio.run, history.aget_messages())
    assert result

# 压力测试
from locust import HttpUser, task, between

class AgentUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def send_message(self):
        self.client.post("/api/chat/test/message", json={
            "message": "测试消息"
        })
```

## Bug 报告模板

```python
Bug(
    id="BUG-001",
    title="Checkpoint 迁移时 metadata 丢失",
    description="从 SupabaseRlsMemory 迁移到 PostgresSaver 时，"
               "部分消息的 metadata 字段转换失败",
    severity="high",
    status="open",
    steps_to_reproduce=[
        "1. 创建旧格式 session",
        "2. 执行迁移脚本",
        "3. 检查 metadata 字段"
    ],
    expected_result="metadata 完整保留",
    actual_result="metadata 为空",
    fix_suggestion="在迁移脚本中添加字段映射"
)
```

## 性能基准

| 指标 | 目标 | 测量方法 |
|------|------|---------|
| P50 延迟 | < 1s | pytest-benchmark |
| P95 延迟 | < 2s | pytest-benchmark |
| 缓存命中率 | > 60% | 监控统计 |
| 并发能力 | > 100 QPS | locust |

## 常见问题

### Q: 如何测试异步代码？
**A**: 使用 pytest-asyncio
```python
@pytest.mark.asyncio
async def test_async_function():
    result = await my_async_function()
    assert result == expected
```

### Q: 如何 Mock 数据库？
**A**: 使用 pytest.mock
```python
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_with_mock_db():
    with patch('supabase_client.table') as mock_table:
        mock_table.return_value.insert.execute.return_value = Mock(data=[])

        result = await function_with_db()
```

### Q: 如何测试流式输出？
**A**: 使用异步生成器
```python
async def test_stream_output():
    chunks = []
    async for chunk in agent.stream("test"):
        chunks.append(chunk)

    assert len(chunks) > 0
```
