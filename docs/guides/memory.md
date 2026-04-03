# LangChain Agent Memory System Comparison: In-Memory vs Supabase

> **Goal**: Compare two memory approaches for LangChain agents with MCP integration
> - **Approach 1**: In-Memory Memory (InMemorySaver)
> - **Approach 2**: Supabase-backed Memory (PostgresSaver + Supabase)

---

## Executive Summary

| Aspect | In-Memory Memory | Supabase Memory |
|--------|-----------------|-----------------|
| **Persistence** | ❌ Lost on restart | ✅ Persistent across restarts |
| **Multi-process** | ❌ Not supported | ✅ Full support |
| **Scalability** | ❌ Limited by RAM | ✅ Scales with DB |
| **Setup Complexity** | ✅ Zero config | ⚠️ Requires DB setup |
| **Performance** | ✅ Fast (no I/O) | ⚠️ Network latency |
| **Production Ready** | ❌ Development only | ✅ Production grade |
| **Cross-thread memory** | ❌ Thread-scoped only | ✅ Cross-thread via store |

---

## Architecture Overview

### Memory Types in LangGraph

```
┌─────────────────────────────────────────────────────────────┐
│                    LangChain Agent                          │
│  ┌─────────────────────────────────────────────────────┐   │
│  │  Short-term Memory (Thread-level)                   │   │
│  │  - Checkpointer: Saves conversation state           │   │
│  │  - thread_id: Isolates conversations               │   │
│  └─────────────────────────────────────────────────────┘   │
│  ┌─────────────────────────────────────────────────────┐   │
│  │  Long-term Memory (Cross-thread)                    │   │
│  │  - Store: User preferences, facts across sessions  │   │
│  │  - namespace: (user_id, agent_id, memories)        │   │
│  └─────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

---

## Approach 1: In-Memory Memory (InMemorySaver)

### Implementation

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, MessagesState, START
from langgraph.store.base import BaseStore
from langgraph.store.in_memory import InMemoryStore
from langchain_anthropic import ChatAnthropic
from langchain_core.runnables import RunnableConfig

# Initialize in-memory components
checkpointer = InMemorySaver()
store = InMemoryStore()

# Define agent with memory
model = ChatAnthropic(model="claude-sonnet-4-5-20250929")

def call_model(
    state: MessagesState,
    config: RunnableConfig,
    *,
    store: BaseStore,
):
    user_id = config["configurable"]["user_id"]

    # Retrieve long-term memories
    namespace = ("memories", user_id)
    memories = store.search(namespace, query=str(state["messages"][-1].content))
    info = "\n".join([d.value["data"] for d in memories])

    system_msg = f"You are a helpful assistant. User info: {info}"

    # Store new memories if requested
    last_message = state["messages"][-1]
    if "remember" in last_message.content.lower():
        import uuid
        memory = "User name is Bob"
        store.put(namespace, str(uuid.uuid4()), {"data": memory})

    response = model.invoke(
        [{"role": "system", "content": system_msg}] + state["messages"]
    )
    return {"messages": response}

# Build graph
builder = StateGraph(MessagesState)
builder.add_node("call_model", call_model)
builder.add_edge(START, "call_model")

graph = builder.compile(
    checkpointer=checkpointer,
    store=store,
)

# Usage with thread isolation
config = {
    "configurable": {
        "thread_id": "1",
        "user_id": "user_123",
    }
}

result = graph.invoke(
    {"messages": [{"role": "user", "content": "Hi! Remember: my name is Bob"}]},
    config,
)
```

### Key Characteristics

**Pros:**
- **Zero setup**: No database configuration needed
- **Fast**: All operations are in-memory
- **Simple**: No external dependencies

**Cons:**
- **Ephemeral**: All data lost on restart
- **Single-process**: Cannot share memory across processes
- **Limited scalability**: Bound by process memory
- **No recovery**: Crashes lose all conversation state

---

## Approach 2: Supabase Memory (PostgresSaver)

### Implementation

```python
import os
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore
from langgraph.graph import StateGraph, MessagesState, START
from langgraph.store.base import BaseStore
from langchain_anthropic import ChatAnthropic
from langchain_core.runnables import RunnableConfig
import uuid

# Supabase connection string
# Format: postgresql://postgres:[YOUR-PASSWORD]@db.[YOUR-PROJECT-REF].supabase.co:5432/postgres
DB_URI = os.environ.get("SUPABASE_DB_URI")

# Initialize Supabase-backed components
with (
    PostgresStore.from_conn_string(DB_URI) as store,
    PostgresSaver.from_conn_string(DB_URI) as checkpointer,
):
    # Run once to setup tables
    # store.setup()
    # checkpointer.setup()

    model = ChatAnthropic(model="claude-sonnet-4-5-20250929")

    def call_model(
        state: MessagesState,
        config: RunnableConfig,
        *,
        store: BaseStore,
    ):
        user_id = config["configurable"]["user_id"]

        # Retrieve long-term memories from Supabase
        namespace = ("memories", user_id)
        memories = store.search(namespace, query=str(state["messages"][-1].content))
        info = "\n".join([d.value["data"] for d in memories])

        system_msg = f"You are a helpful assistant. User info: {info}"

        # Store new memories in Supabase
        last_message = state["messages"][-1]
        if "remember" in last_message.content.lower():
            memory = "User name is Bob"
            store.put(namespace, str(uuid.uuid4()), {"data": memory})

        response = model.invoke(
            [{"role": "system", "content": system_msg}] + state["messages"]
        )
        return {"messages": response}

    # Build graph
    builder = StateGraph(MessagesState)
    builder.add_node("call_model", call_model)
    builder.add_edge(START, "call_model")

    graph = builder.compile(
        checkpointer=checkpointer,
        store=store,
    )

    # Usage: Consistent across different threads/processes
    config = {
        "configurable": {
            "thread_id": "1",  # Can be different thread
            "user_id": "user_123",  # Same user ID preserves memories
        }
    }

    result = graph.invoke(
        {"messages": [{"role": "user", "content": "what is my name?"}]},
        config,
    )
```

### Supabase Setup

1. **Create a Supabase project**: https://supabase.com
2. **Get connection string**:
   - Go to Project Settings > Database
   - Copy the URI (format: `postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres`)
3. **Install dependencies**:
```bash
pip install -U "psycopg[binary,pool]" langgraph langgraph-checkpoint-postgres
```

4. **Environment variable**:
```bash
export SUPABASE_DB_URI="postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres"
```

### Key Characteristics

**Pros:**
- **Persistent**: Survives restarts and crashes
- **Multi-process**: Multiple agent instances can share memory
- **Cross-thread**: User memories accessible across different conversations
- **Scalable**: Scales with Supabase infrastructure
- **Production-ready**: Built-in backups, replication, high availability
- **Consistent**: ACID guarantees via PostgreSQL

**Cons:**
- **Setup required**: Need Supabase account and configuration
- **Network latency**: Database I/O slower than in-memory
- **Cost**: Free tier has limits; paid tier for production
- **Dependency**: External service dependency

---

## Integration with MCP Tools

```python
from langchain_mcp_adapters import load_mcp_tools
from mcp_client import ClientSession, StdioServerParameters

# Load MCP tools from ragflow MCP server
async def setup_agent_with_mcp():
    # Connect to MCP server
    server_params = StdioServerParameters(
        command="python",
        args=["mcp/server/server.py", "--mode=self-host"],
        env={"RAGFLOW_MCP_BASE_URL": "http://127.0.0.1:9380"}
    )

    async with ClientSession(server_params) as session:
        # Initialize session
        await session.initialize()

        # Load tools
        mcp_tools = await load_mcp_tools(session)

        # Create agent with MCP tools + memory
        from langchain.agents import create_agent

        agent = create_agent(
            model="claude-sonnet-4-5-20250929",
            tools=mcp_tools,
            checkpointer=checkpointer,  # InMemorySaver or PostgresSaver
            store=store,                 # InMemoryStore or PostgresStore
        )

        return agent
```

---

## When to Use Each Approach

### Use In-Memory Memory When:
- ✅ **Development/Testing**: Quick prototyping and debugging
- ✅ **Single-process demos**: Temporary demonstrations
- ✅ **Stateless agents**: No need for conversation history
- ✅ **No persistence requirement**: Lost context is acceptable

### Use Supabase Memory When:
- ✅ **Production deployments**: Real users with persistent data
- ✅ **Multi-instance**: Multiple agent servers behind load balancer
- ✅ **Cross-session memory**: User preferences across conversations
- ✅ **Auditability**: Need conversation history for compliance
- ✅ **Recovery**: Resume conversations after crashes
- ✅ **Analytics**: Query conversation data for insights

---

## Database Schema (Supabase)

### Checkpointer Tables (auto-created by `PostgresSaver`)

```sql
-- Stores conversation checkpoints
CREATE TABLE checkpoints (
    thread_id TEXT,
    checkpoint_id TEXT,
    parent_checkpoint_id TEXT,
    checkpoint JSONB,
    metadata JSONB,
    PRIMARY KEY (thread_id, checkpoint_id)
);

-- Stores checkpoint writes
CREATE TABLE checkpoint_writes (
    thread_id TEXT,
    checkpoint_id TEXT,
    task_id TEXT,
    idx INTEGER,
    channel TEXT,
    value JSONB,
    PRIMARY KEY (thread_id, checkpoint_id, task_id, idx)
);
```

### Store Tables (auto-created by `PostgresStore`)

```sql
-- Stores long-term memories
CREATE TABLE store (
    namespace TEXT[],
    key TEXT,
    value JSONB,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    PRIMARY KEY (namespace, key)
);

-- Full-text search for memories
CREATE INDEX store_namespace_idx ON store USING GIN (namespace);
CREATE INDEX store_value_idx ON store USING GIN (value);
```

---

## Performance Considerations

### In-Memory Performance
- **Read**: ~0.1ms (direct memory access)
- **Write**: ~0.1ms (direct memory access)
- **Concurrent users**: Limited by single process
- **Memory footprint**: Grows with conversation length

### Supabase Performance
- **Read**: ~10-50ms (network + query)
- **Write**: ~20-100ms (network + write)
- **Concurrent users**: Scales with Supabase connection pool
- **Optimizations**:
  - Enable connection pooling
  - Use Supabase edge functions for closer proximity
  - Cache frequently accessed memories
  - Implement trimming for long conversations

---

## Migration Strategy

### From In-Memory to Supabase

```python
# Migration script
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore

# Export from in-memory
old_checkpointer = InMemorySaver()
# ... agent runs and builds up memory ...

# Import to Supabase
DB_URI = "postgresql://..."
with PostgresSaver.from_conn_string(DB_URI) as new_checkpointer:
    # Copy checkpoints
    for thread_id in old_checkpointer.list_threads():
        config = {"configurable": {"thread_id": thread_id}}
        checkpoint = old_checkpointer.get(config)
        new_checkpointer.put(config, checkpoint)
```

---

## Best Practices

### 1. Thread ID Management
```python
# Map ragflow conversation_id to thread_id
import uuid

def get_thread_id(conversation_id: str) -> str:
    """Convert ragflow conversation ID to thread_id"""
    return f"ragflow_{conversation_id}"

config = {
    "configurable": {
        "thread_id": get_thread_id("conv_123"),
        "user_id": "user_123",
    }
}
```

### 2. Memory Trimming
```python
from langchain.agents.middleware import after_model
from langgraph.checkpoint.memory import InMemorySaver

@after_model
def trim_conversation(state, config):
    """Keep only last 10 messages to avoid token bloat"""
    messages = state["messages"]
    if len(messages) > 10:
        return {"messages": messages[-10:]}
    return None

agent = create_agent(
    model="claude-sonnet-4-5-20250929",
    tools=[],
    checkpointer=checkpointer,
    middleware=[trim_conversation],
)
```

### 3. Memory Namespace Strategy
```python
# Organize memories by hierarchy
namespace_preferences = ("user_123", "preferences")
namespace_facts = ("user_123", "facts")
namespace_history = ("user_123", "interaction_history")

# Store different types
store.put(namespace_preferences, "theme", {"data": "dark_mode"})
store.put(namespace_facts, "name", {"data": "Bob"})
store.put(namespace_history, "last_query", {"data": "weather query"})
```

### 4. Error Handling
```python
def call_model_with_fallback(
    state: MessagesState,
    config: RunnableConfig,
    *,
    store: BaseStore,
):
    try:
        # Try to load from Supabase
        memories = store.search(namespace, query=...)
    except Exception as e:
        # Fallback to no memory if DB unavailable
        logger.warning(f"Memory unavailable: {e}")
        memories = []

    # Continue with degraded experience
    ...
```

---

## Security Considerations

### In-Memory
- ✅ Data never leaves process memory
- ✅ No external attack surface
- ❌ No access control (anyone with process access)
- ❌ No audit trail

### Supabase
- ✅ Row-Level Security (RLS) for multi-tenancy
- ✅ Auth integration via Supabase Auth
- ✅ Audit logs via Supabase dashboard
- ⚠️ Must secure connection string
- ⚠️ Network traffic encryption required

```python
# Enable RLS in Supabase
# SQL: ALTER TABLE checkpoints ENABLE ROW LEVEL SECURITY;
# SQL: CREATE POLICY user_access ON checkpoints
#      USING (configurable->>'user_id' = current_user_id());
```

---

## Cost Comparison

| Resource | In-Memory | Supabase (Free) | Supabase (Pro) |
|----------|-----------|-----------------|----------------|
| **Storage** | RAM only | 500 MB | 8 GB |
| **Rows** | Unlimited | 10,000 | Unlimited |
| **Connections** | 1 process | 60 concurrent | Unlimited |
| **Cost** | $0 | $0 | $25/month |

---

## Recommendations for RAGFlow

### Phase 1: Development (Now)
```python
# Use InMemorySaver for rapid development
checkpointer = InMemorySaver()
store = InMemoryStore()
```

### Phase 2: Production (Later)
```python
# Migrate to Supabase for production
DB_URI = os.environ["SUPABASE_DB_URI"]
checkpointer = PostgresSaver.from_conn_string(DB_URI)
store = PostgresStore.from_conn_string(DB_URI)

# Run setup once
store.setup()
checkpointer.setup()
```

---

## Detailed Memory Storage Design (Recommended Architecture)

> **Scope**: This section defines a **detailed, implementable** memory/storage design for the recommended structure:
>
> - **Claude Code skills** = request entry / “remote control”
> - **LangGraph multi-agent service** = primary orchestrator (stateful, owns memory)
> - **RAGFlow MCP server** = capability layer (retrieval/upload/parse/download)
>
> Key principle: **Memory ≠ Artifact**  
> - **Memory** is for agent reasoning and continuity (conversation state, preferences, facts)  
> - **Artifact** is business output (processed PDFs, reports, structured extracts)

### Goals

- **Reliability**: Support crash/restart recovery (Phase 2)
- **Multi-user**: Isolate memory by user/tenant, support multiple threads
- **Auditability**: Keep an append-only interaction log for compliance/debugging
- **Low coupling**: Avoid binding LangGraph memory to RAGFlow internal DB schema
- **Migration path**: Start with in-memory (Phase 1), migrate to Supabase/Postgres (Phase 2)

---

## Terminology and Storage Layers

| Layer | What it stores | Used for | Recommended backend |
|------|-----------------|----------|---------------------|
| **Short-term state** (Checkpointer) | Workflow checkpoints, intermediate state snapshots | Resume / replay / recover a thread | Phase 1: `InMemorySaver` → Phase 2: `PostgresSaver` (Supabase) |
| **Long-term memory** (Store) | User facts/preferences, “remembered” info, embeddings-free searchable text memories | Cross-thread personalization | Phase 1: `InMemoryStore` → Phase 2: `PostgresStore` (Supabase) |
| **Interaction history** (Event log) | Append-only user/agent/tool events | Audit, analytics, debugging, replay | Phase 2: Supabase table `interaction_events` (custom) |
| **Artifacts** | PDFs, reports, extracted JSON, citations | Reuse outputs, download results | Prefer: RAGFlow (MinIO+MySQL) or dedicated artifact store |

---

## Identity Model (user_id / thread_id / tenant_id)

### Required identifiers

- **tenant_id**: Your company/organization scope (optional if single-tenant)
- **user_id**: The stable ID of the end-user (the person using Claude Code)
- **thread_id**: A stable ID for one “conversation/task thread”

### Recommended thread_id format

Prefer deterministic IDs (good for recovery):

```text
thread_id = "<product>:<tenant_id>:<user_id>:<session_or_task_id>"
```

Examples:
- `thread_id = "claudecode:acme:user_42:chat_20260128_001"`
- If you want to map RAGFlow conversation:
  - `thread_id = f"ragflow:{tenant_id}:{user_id}:{ragflow_conversation_id}"`

### Where IDs come from in Claude Code skills

- **user_id**:
  - If Claude Code provides an account identifier, pass it through.
  - Otherwise, define a lightweight mapping strategy (e.g., config file / login tool) to provide a stable `user_id`.
- **thread_id**:
  - Use “current chat session id” if available, else generate at skill entry and persist in your history backend.

---

## Data Flow (End-to-End Example)

### Example: “Summarize PDF and save output”

1. **User** types in Claude Code chat:
   - “Summarize this PDF and save the processed PDF.”
2. **Claude Code skill** builds a structured request:
   - `{ tenant_id, user_id, thread_id, task_type, inputs, output_policy }`
3. **Skill calls orchestrator** (HTTP or MCP tool):
   - `orchestrator.run_task(payload)`
4. **LangGraph orchestrator**:
   - Loads **checkpointer** state for `thread_id`
   - Loads **long-term store** memories for `(tenant_id,user_id)`
   - Runs multi-agent graph; calls RAGFlow via MCP tools when needed
5. **Orchestrator writes**:
   - **checkpointer**: checkpoints after key steps
   - **interaction_events**: user message, tool calls, outcomes
   - **store**: if user asked to “remember” something
   - **artifacts**: upload output PDF to RAGFlow dataset (or artifact store)
6. **Skill displays result** and returns references/artifact handle.

---

## Phase 1 Implementation (Development): InMemorySaver + InMemoryStore

### What you get
- Fast iteration; no DB setup
- Useful for local testing and debugging multi-agent logic

### What you do NOT get
- No persistence across orchestrator restarts
- Not safe for multi-instance deployment

### Minimum contract you must enforce (even in Phase 1)
- Always provide `user_id` + `thread_id`
- Keep a consistent `namespace` strategy for the store

Recommended namespaces:

```python
# Long-term memories (searchable text)
namespace_facts = ("memories", tenant_id, user_id, "facts")
namespace_prefs = ("memories", tenant_id, user_id, "preferences")

# Optional: interaction summaries (not raw logs)
namespace_summaries = ("memories", tenant_id, user_id, "summaries")
```

---

## Phase 2 Implementation (Production): Supabase PostgresSaver + PostgresStore + Event Log

### A) Checkpointer (Short-term state)

- Use `PostgresSaver.from_conn_string(SUPABASE_DB_URI)`
- One-time setup creates the checkpoint tables (LangGraph-managed)
- Key partition: `thread_id`

### B) Store (Long-term memory)

- Use `PostgresStore.from_conn_string(SUPABASE_DB_URI)`
- One-time setup creates the store tables (LangGraph-managed)
- Key partition: `namespace` (includes tenant_id, user_id)

### C) Interaction history (Append-only event log)

LangGraph’s store is not a perfect append-only audit log. For audit/debug, add a dedicated table.

#### Table: interaction_events (custom)

```sql
CREATE TABLE IF NOT EXISTS interaction_events (
  id               BIGSERIAL PRIMARY KEY,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  thread_id        TEXT NOT NULL,
  role             TEXT NOT NULL,           -- user | assistant | tool | system
  event_type       TEXT NOT NULL,           -- message | tool_call | tool_result | error | checkpoint | artifact
  content_text     TEXT NULL,               -- human-readable
  content_json     JSONB NULL,              -- structured payload
  tool_name        TEXT NULL,
  tool_args        JSONB NULL,
  tool_latency_ms  INTEGER NULL,
  status           TEXT NULL,               -- ok | fail
  error_code       TEXT NULL,
  error_message    TEXT NULL,
  artifact_ref     JSONB NULL               -- {provider, id, url?, ragflow_dataset_id?, ragflow_document_id?}
);

CREATE INDEX IF NOT EXISTS idx_events_user_thread_time
  ON interaction_events (tenant_id, user_id, thread_id, created_at DESC);
```

#### Event writing rules

- Log **user input** (role=user, event_type=message)
- Log **assistant output** (role=assistant, event_type=message)
- Log **tool calls/results** (role=tool, event_type=tool_call/tool_result)
- Log **errors** (event_type=error) with stable codes
- Log **artifact creation** (event_type=artifact) with references

---

## Artifact Storage (Processed PDFs, Reports, Extracted JSON)

This is separate from “memory”. Recommended default: store artifacts in RAGFlow.

### Option 1 (Recommended for RAGFlow-first): Store artifacts in RAGFlow

- Upload processed PDFs to a dedicated dataset:
  - Dataset naming pattern: `artifacts/<tenant_id>/<user_id>` or `artifacts/<team>`
- Keep a mapping record in `interaction_events.artifact_ref`:
  - `{"provider":"ragflow","dataset_id":"...","document_id":"...","filename":"..."}`

### Option 2: Dedicated artifact store

- Blob storage: MinIO/S3/local disk
- Metadata: Supabase table `artifacts`
- Keep references in `interaction_events`

---

## Security / Multi-tenancy Notes

- Treat `SUPABASE_DB_URI` as a secret; never log it.
- Enforce tenant/user isolation:
  - Namespace strategy must include `tenant_id` + `user_id`
  - Event log table must include `tenant_id` + `user_id`
- For Supabase:
  - Consider RLS policies if you expose DB access beyond the orchestrator service.

---

## Migration Plan (Phase 1 → Phase 2)

### Recommended approach
- Keep the same `thread_id` and `namespace` rules from day one.
- When moving to Supabase:
  - Swap `InMemorySaver` → `PostgresSaver`
  - Swap `InMemoryStore` → `PostgresStore`
  - Add `interaction_events` writing

### What you typically do NOT migrate
- In-memory checkpoints (Phase 1) are usually disposable.
- If you must migrate, export “summaries” and user “facts/preferences” into the store.

---

## Minimal Orchestrator API Contract (for Claude Code skills)

> This is the only “memory-aware” contract the skill needs.

### Input (skill → orchestrator)

```json
{
  "tenant_id": "acme",
  "user_id": "user_42",
  "thread_id": "claudecode:acme:user_42:chat_20260128_001",
  "task_type": "document.process",
  "inputs": {
    "source": {"type": "file_path", "value": "/path/to/file.pdf"}
  },
  "ragflow": {
    "dataset_scope": ["<dataset_id>"]
  },
  "output_policy": {
    "save_artifacts_to": "ragflow",
    "artifact_dataset": "artifacts/acme/user_42"
  }
}
```

### Output (orchestrator → skill)

```json
{
  "status": "ok",
  "thread_id": "...",
  "answer_markdown": "...",
  "citations": [{"dataset_id":"...","document_id":"...","chunk_id":"..."}],
  "artifacts": [{"provider":"ragflow","dataset_id":"...","document_id":"...","filename":"processed.pdf"}]
}
```

### Integration with RAGFlow Conversations
```python
# Map ragflow conversation_id to thread_id
from api.db.services.conversation_service import ConversationService

def get_thread_for_ragflow(conv_id: str) -> dict:
    """Get or create thread_id for ragflow conversation"""
    conv = ConversationService.get_by_id(conv_id)
    thread_id = conv.reference or f"ragflow_{conv.id}"
    return {
        "configurable": {
            "thread_id": thread_id,
            "user_id": conv.user_id,
        }
    }
```

---

## References

- **LangGraph Checkpointers**: [Documentation](https://docs.langchain.com/oss/python/langgraph/persistence)
- **PostgresSaver Implementation**: [langgraph-checkpoint-postgres](https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres)
- **Supabase Python Client**: [GitHub](https://github.com/supabase/supabase-py)
- **LangChain Memory Guide**: [Short-term & Long-term Memory](https://docs.langchain.com/oss/python/langchain/short-term-memory)
