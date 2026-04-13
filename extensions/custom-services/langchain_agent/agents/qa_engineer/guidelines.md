# QA Engineer - Development Guide

## Test Strategy

### Test Pyramid
```
      /\
     /E2E\       10% (Few)
    /------\
   /Integration\  30% (Moderate)
  /----------\
 /  Unit Tests  \  60% (Many)
/____________\
```

### Unit Tests
```python
import pytest
from supabase_chat_history import SupabaseChatMessageHistory

@pytest.mark.asyncio
async def test_aadd_messages():
    """Test adding messages"""
    history = SupabaseChatMessageHistory("test-session", mock_supabase)

    await history.aadd_messages([HumanMessage("Test")])

    messages = await history.aget_messages()
    assert len(messages) == 1
    assert messages[0].content == "Test"

@pytest.mark.asyncio
async def test_message_order():
    """Test message order"""
    history = SupabaseChatMessageHistory("test", mock_supabase)

    await history.aadd_messages([
        HumanMessage("First"),
        AIMessage("Second"),
        HumanMessage("Third")
    ])

    messages = await history.aget_messages()
    assert [m.content for m in messages] == ["First", "Second", "Third"]
```

### Integration Tests
```python
@pytest.mark.asyncio
async def test_agent_with_checkpointer():
    """Test Agent and Checkpointer integration"""
    app = create_agent_graph()
    config = {"configurable": {"thread_id": "test-thread"}}

    # First call
    result1 = await app.ainvoke({
        "messages": [HumanMessage(content="Hello")]
    }, config)

    # Get checkpoint
    state = app.get_state(config)
    assert len(state.values["messages"]) == 2

    # Second call
    result2 = await app.ainvoke({
        "messages": [HumanMessage(content="What's my name")]
    }, config)

    # Verify history preserved
    state = app.get_state(config)
    assert len(state.values["messages"]) == 4
```

### Performance Tests
```python
@pytest.mark.benchmark
def test_message_retrieval_latency(benchmark):
    """Test message retrieval latency"""
    history = SupabaseChatMessageHistory("test", supabase)
    result = benchmark(asyncio.run, history.aget_messages())
    assert result

# Stress test
from locust import HttpUser, task, between

class AgentUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def send_message(self):
        self.client.post("/api/chat/test/message", json={
            "message": "Test message"
        })
```

## Bug Report Template

```python
Bug(
    id="BUG-001",
    title="Checkpoint migration metadata丢失",
    description="When migrating from SupabaseRlsMemory to PostgresSaver, "
               "some message metadata field conversions failed",
    severity="high",
    status="open",
    steps_to_reproduce=[
        "1. Create old format session",
        "2. Run migration script",
        "3. Check metadata field"
    ],
    expected_result="metadata fully preserved",
    actual_result="metadata is empty",
    fix_suggestion="Add field mapping in migration script"
)
```

## Performance Benchmarks

| Metric | Target | Measurement Method |
|--------|--------|-------------------|
| P50 Latency | < 1s | pytest-benchmark |
| P95 Latency | < 2s | pytest-benchmark |
| Cache Hit Rate | > 60% | Monitoring stats |
| Concurrency | > 100 QPS | locust |

## Common Questions

### Q: How to test async code?
**A**: Use pytest-asyncio
```python
@pytest.mark.asyncio
async def test_async_function():
    result = await my_async_function()
    assert result == expected
```

### Q: How to mock database?
**A**: Use pytest.mock
```python
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_with_mock_db():
    with patch('supabase_client.table') as mock_table:
        mock_table.return_value.insert.execute.return_value = Mock(data=[])

        result = await function_with_db()
```

### Q: How to test streaming output?
**A**: Use async generators
```python
async def test_stream_output():
    chunks = []
    async for chunk in agent.stream("test"):
        chunks.append(chunk)

    assert len(chunks) > 0
```
