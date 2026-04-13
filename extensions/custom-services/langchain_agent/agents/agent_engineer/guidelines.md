# Agent Engineer - Development Guide

## LangGraph Best Practices

### State Definition
```python
from typing import Annotated, TypedDict
from langchain_core.messages import add_messages, BaseMessage

class AgentState(TypedDict):
    # Messages auto-accumulate
    messages: Annotated[list[BaseMessage], add_messages]

    # User context
    user_id: str
    session_id: str
    dataset_ids: list[str]

    # Query processing
    query_type: str
    query_intent: str | None

    # Retrieval related
    retrieved_docs: list[Document]
    retrieval_source: str

    # Response quality
    response_quality: float
    needs_refinement: bool
```

### Node Implementation
```python
async def preprocessor_node(state: AgentState, config: dict) -> dict:
    """Query preprocessing node"""
    query = state["messages"][-1].content

    # 1. Query classification
    query_type = await classify_query(query)
    if query_type == "simple_chat":
        return {"query_type": "simple_chat", "needs_refinement": False}

    # 2. Query rewriting
    rewritten = await rewrite_query(query, state["messages"][:-1])

    # 3. Intent detection
    intent = await detect_intent(rewritten)

    return {
        "query_type": query_type,
        "rewritten_query": rewritten,
        "query_intent": intent
    }
```

### Workflow Building
```python
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver

# Create graph
workflow = StateGraph(AgentState)
workflow.add_node("preprocessor", preprocessor_node)
workflow.add_node("retriever", retriever_node)
workflow.add_node("agent", agent_node)
workflow.add_node("validator", validator_node)

# Set entry point
workflow.set_entry_point("preprocessor")

# Add edges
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

# Compile
checkpointer = PostgresSaver.from_conn_string(DATABASE_URL)
app = workflow.compile(checkpointer=checkpointer)
```

## Common Issues

### Q: Checkpointer not saving state?
**A**: Ensure config has thread_id:
```python
config = {"configurable": {"thread_id": "session-123"}}
result = await app.ainvoke(initial_state, config)
```

### Q: State not passing between nodes?
**A**: Return dict auto-merges into State:
```python
async def my_node(state: AgentState) -> dict:
    return {"new_field": "value"}  # Auto-merge
```

### Q: How to debug LangGraph?
**A**: Use LangSmith:
```python
import os
os.environ["LANGCHAIN_TRACING_V2"] = "true"
os.environ["LANGCHAIN_API_KEY"] = "lsv2_..."
```
