# Agent Engineer - 开发指南

## LangGraph 最佳实践

### State 定义
```python
from typing import Annotated, TypedDict
from langchain_core.messages import add_messages, BaseMessage

class AgentState(TypedDict):
    # 消息自动累积
    messages: Annotated[list[BaseMessage], add_messages]

    # 用户上下文
    user_id: str
    session_id: str
    dataset_ids: list[str]

    # 查询处理
    query_type: str
    query_intent: str | None

    # 检索相关
    retrieved_docs: list[Document]
    retrieval_source: str

    # 响应质量
    response_quality: float
    needs_refinement: bool
```

### 节点实现
```python
async def preprocessor_node(state: AgentState, config: dict) -> dict:
    """查询预处理节点"""
    query = state["messages"][-1].content

    # 1. 查询分类
    query_type = await classify_query(query)
    if query_type == "simple_chat":
        return {"query_type": "simple_chat", "needs_refinement": False}

    # 2. 查询重写
    rewritten = await rewrite_query(query, state["messages"][:-1])

    # 3. 意图识别
    intent = await detect_intent(rewritten)

    return {
        "query_type": query_type,
        "rewritten_query": rewritten,
        "query_intent": intent
    }
```

### 工作流构建
```python
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver

# 创建图
workflow = StateGraph(AgentState)
workflow.add_node("preprocessor", preprocessor_node)
workflow.add_node("retriever", retriever_node)
workflow.add_node("agent", agent_node)
workflow.add_node("validator", validator_node)

# 设置入口
workflow.set_entry_point("preprocessor")

# 添加边
workflow.add_conditional_edges(
    "preprocessor",
    lambda s: "agent" if s["query_type"] == "simple_chat" else "retriever"
)
workflow.add_edge("retriever", "agent")
workflow.add_edge("agent", "validator")
workflow.add_conditional_edges(
    "validator",
    lambda s: "retriever" if s["needs_refinement"] else END,
    {"retriever": "retriever", "end": END}
)

# 编译
checkpointer = PostgresSaver.from_conn_string(DATABASE_URL)
app = workflow.compile(checkpointer=checkpointer)
```

## 常见问题

### Q: Checkpointer 不保存状态？
**A**: 确保 config 有 thread_id：
```python
config = {"configurable": {"thread_id": "session-123"}}
result = await app.ainvoke(initial_state, config)
```

### Q: 节点之间不传递状态？
**A**: 返回字典会自动合并到 State：
```python
async def my_node(state: AgentState) -> dict:
    return {"new_field": "value"}  # 自动合并
```

### Q: 如何调试 LangGraph？
**A**: 使用 LangSmith：
```python
import os
os.environ["LANGCHAIN_TRACING_V2"] = "true"
os.environ["LANGCHAIN_API_KEY"] = "lsv2_..."
```
