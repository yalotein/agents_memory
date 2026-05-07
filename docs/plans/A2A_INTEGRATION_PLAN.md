# A2A Integration Deployment Plan

> Goal: Enable other agents to call RAGFlow Langchain Agent
>
> Created: 2026-05-07
>
> Status: Pending approval

---

## 1. Current Status Analysis

### 1.1 Completed Components

| Component | Status | File Path |
|-----------|--------|-----------|
| A2A Model Definitions | ✅ Complete | [extensions/a2a/models.py](../../extensions/a2a/models.py) |
| A2A Server | ✅ Complete | [extensions/a2a/server.py](../../extensions/a2a/server.py) |
| A2A Client | ✅ Complete | [extensions/a2a/client.py](../../extensions/a2a/client.py) |
| Agent Registry | ✅ Complete | [extensions/a2a/registry.py](../../extensions/a2a/registry.py) |
| Agent Configuration | ✅ Complete | [config/agents.yaml](../../config/agents.yaml) |
| Langchain Agent | ✅ Complete | [extensions/custom-services/langchain_agent/enhanced_agent_runner.py](../../extensions/custom-services/langchain_agent/enhanced_agent_runner.py) |
| FastAPI Application | ✅ Complete | [extensions/custom-services/langchain_agent/api.py](../../extensions/custom-services/langchain_agent/api.py) |
| Docker Compose | ✅ Complete | [docker-compose.core.yml](../../docker-compose.core.yml) |

### 1.2 Missing Components (Need to Complete Deployment)

| Component | Status | Description |
|-----------|--------|-------------|
| A2A & API Integration | ❌ Missing | api.py needs to mount A2A Server |
| A2A Handler Registration | ❌ Missing | Need to define actual action handlers |
| Environment Variables | ❌ Missing | A2A_AGENT_ID, A2A_API_KEY, etc. |
| Docker Compose Update | ❌ Missing | Need to add A2A environment variables |
| Deployment Testing | ❌ Missing | Verify A2A communication works |

---

## 2. Deployment Goals

### 2.1 Functional Goals

```
Other Agents (Agent B/C)
        │
        │ HTTP POST /a2a/call
        │ Headers: X-Agent-API-Key, X-Request-ID, X-Caller-Agent
        │ Body: { action, params, context }
        ▼
┌───────────────────────────────────────────────────────────────┐
│                    RAGFlow Agent (This Agent)                │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │  FastAPI App (api.py)                                   │  │
│  │  ├── /health                                            │  │
│  │  ├── /chat                                              │  │
│  │  ├── /agent                                             │  │
│  │  └── /a2a/call  ← A2A Server mount point               │  │
│  └─────────────────────────────────────────────────────────┘  │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │  A2A Handlers (Processors)                              │  │
│  │  ├── query_knowledge      → Knowledge base query        │  │
│  │  ├── rag_chat             → RAG conversation            │  │
│  │  ├── semantic_search      → Semantic search            │  │
│  │  └── get_session_history  → Session history             │  │
│  └─────────────────────────────────────────────────────────┘  │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │  EnhancedTrueAgent (Core Logic)                         │  │
│  │  └── run_agent_turn()                                   │  │
│  └─────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────┘
        │
        │ A2AResponse { status, data, trace_id }
        ▼
   Return to caller Agent
```

### 2.2 Call Example

```bash
# Agent B calls RAGFlow Agent's knowledge base query
curl -X POST http://ragflow-agent:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: req-123" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "query_knowledge",
    "params": {
      "query": "How to use Python for data analysis?",
      "dataset_ids": ["dataset1"],
      "limit": 5
    },
    "context": {
      "user_id": "user-123",
      "session_id": "session-456"
    }
  }'

# Response
{
  "request_id": "req-123",
  "status": "success",
  "data": {
    "answer": "Python data analysis primarily uses pandas, numpy, and other libraries...",
    "sources": [...]
  },
  "trace_id": null
}
```

---

## 3. Implementation Plan

### Phase 1: A2A Integration to API (Core)

#### 3.1 Modify api.py

**File**: [extensions/custom-services/langchain_agent/api.py](../../extensions/custom-services/langchain_agent/api.py)

**Changes**:
1. Import A2A module
2. Initialize A2A Registry
3. Mount A2A Server to `/a2a` path
4. Register A2A Handlers

```python
# Add imports
from extensions.a2a.server import app as a2a_app, init_registry, register_handler
from extensions.a2a.models import A2ARequest

# In create_app() initialize
def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="ragflow-langchain-agent", version="0.0.1")

    # ... existing initialization code ...

    # ========== A2A Initialization ==========
    a2a_config_path = os.getenv("A2A_CONFIG_PATH", "config/agents.yaml")
    my_agent_id = os.getenv("A2A_AGENT_ID", "ragflow_agent")

    registry = init_registry(config_path=a2a_config_path, my_agent_id=my_agent_id)

    # Register A2A Handlers
    register_handler("query_knowledge", _handle_query_knowledge)
    register_handler("rag_chat", _handle_rag_chat)
    register_handler("semantic_search", _handle_semantic_search)

    # Mount A2A Server
    app.mount("/a2a", a2a_app)

    # ... existing routes ...
```

#### 3.2 Add A2A Handlers

**File**: [extensions/custom-services/langchain_agent/a2a_handlers.py](../../extensions/custom-services/langchain_agent/a2a_handlers.py) (new file)

```python
"""A2A Request Handlers"""
from typing import Dict, Any
from .enhanced_agent_runner import EnhancedTrueAgent
from .ragflow_mcp import RagflowMcpClient
from .models import A2ARequest

async def _handle_query_knowledge(request: A2ARequest) -> Dict[str, Any]:
    """Handle knowledge base query requests"""
    query = request.params.get("query")
    dataset_ids = request.params.get("dataset_ids", [])
    limit = request.params.get("limit", 5)

    # Call RAGFlow MCP for query
    # ... implementation details ...

    return {
        "answer": "...",
        "sources": [...]
    }
```

### Phase 2: Environment Configuration

#### 3.3 Update .env File

**File**: `.env.production` (or `.env`)

```bash
# A2A Configuration
A2A_AGENT_ID=ragflow_agent
A2A_API_KEY=sk_a2a_ragflow_agent_dev
A2A_CONFIG_PATH=/app/config/agents.yaml
```

#### 3.4 Update Docker Compose

**File**: [docker-compose.core.yml](../../docker-compose.core.yml)

Add to `langchain-agent` service:

```yaml
langchain-agent:
  # ... existing configuration ...
  environment:
    # ... existing environment variables ...
    # A2A Configuration
    - A2A_AGENT_ID=ragflow_agent
    - A2A_API_KEY=sk_a2a_ragflow_agent_dev
    - A2A_CONFIG_PATH=/app/config/agents.yaml
  volumes:
    # ... existing volumes ...
    - ./config:/app/config:ro  # Add config file mount
```

### Phase 3: Deployment Verification

#### 3.5 Deployment Steps

```bash
# 1. Build and start services
docker compose -f docker-compose.core.yml up -d --build

# 2. Check service status
docker compose -f docker-compose.core.yml ps

# 3. View logs
docker compose -f docker-compose.core.yml logs -f langchain-agent

# 4. Test health check
curl http://localhost:8008/health

# 5. Test A2A health check
curl http://localhost:8008/a2a/health

# 6. Test A2A call
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "query_knowledge",
    "params": {"query": "Test query"}
  }'
```

---

## 4. File Checklist

### 4.1 Files to Modify

| File | Operation | Description |
|------|-----------|-------------|
| [extensions/custom-services/langchain_agent/api.py](../../extensions/custom-services/langchain_agent/api.py) | Modify | Add A2A integration |
| [docker-compose.core.yml](../../docker-compose.core.yml) | Modify | Add A2A environment variables |

### 4.2 Files to Create

| File | Description |
|------|-------------|
| [extensions/custom-services/langchain_agent/a2a_handlers.py](../../extensions/custom-services/langchain_agent/a2a_handlers.py) | A2A request handlers |
| [.env.a2a](../../.env.a2a) | A2A environment variable configuration |

---

## 5. Risks and Considerations

### 5.1 Compatibility Risks

- Existing `/chat` and `/agent` endpoints remain unaffected
- A2A endpoints are under `/a2a` path, completely independent

### 5.2 Security Risks

- A2A communication relies on API Key authentication
- ACL configuration in config/agents.yaml
- Production environment requires strong password API Keys

### 5.3 Network Risks

- Ensure network connectivity between Agents
- Docker containers must use the same network

---

## 6. Execution Checklist

### Step 1: Code Changes

- [ ] Create `a2a_handlers.py` file
- [ ] Modify `api.py` to add A2A integration
- [ ] Update `docker-compose.core.yml` to add environment variables

### Step 2: Configuration

- [ ] Create `.env.a2a` file
- [ ] Verify `config/agents.yaml` configuration is correct

### Step 3: Deployment

- [ ] Build Docker image
- [ ] Start services
- [ ] Verify health checks

### Step 4: Testing

- [ ] Test `/a2a/health` endpoint
- [ ] Test `/a2a/call` endpoint
- [ ] Test communication with other Agents

---

## 7. Success Criteria

After successful deployment, the following should be possible:

1. **Health check passes**: `curl http://localhost:8008/a2a/health` returns normal
2. **A2A call succeeds**: Other Agents can successfully call `/a2a/call` endpoint
3. **Response format correct**: Returns JSON conforming to `A2AResponse` format
4. **Complete logging**: Each call has complete log records

---

## 8. Time Estimate

| Phase | Estimated Work |
|-------|---------------|
| Phase 1: A2A Integration to API | 30 minutes |
| Phase 2: Environment Configuration | 15 minutes |
| Phase 3: Deployment Verification | 15 minutes |
| **Total** | **~1 hour** |

---

## 9. Future Extensions

After deployment is complete, consider:

1. **Add more Actions**: Extend A2A supported operations
2. **Distributed Tracing**: Add Trace-ID support
3. **Monitoring Metrics**: Add Prometheus metrics
4. **Service Discovery**: Migrate from configuration file to Consul/etcd

---

> **Document Maintenance**: Please update this document during implementation
>
> **Last Updated**: 2026-05-07
>
> **Next Step**: Waiting for user approval to begin implementation
