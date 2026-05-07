# A2A Integration Deployment Complete Report

> Deployment completion date: 2026-05-07
>
> Goal: Enable other agents to call RAGFlow Langchain Agent

---

## Deployment Status: ✅ Complete

---

## I. Completed Changes

### 1. New Files Created

| File | Description |
|------|-------------|
| [extensions/custom-services/langchain_agent/a2a_handlers.py](../../extensions/custom-services/langchain_agent/a2a_handlers.py) | A2A request handlers |
| [.env.a2a](../../.env.a2a) | A2A environment variable configuration |
| [scripts/test_a2a.sh](../../scripts/test_a2a.sh) | A2A deployment verification test script |

### 2. Modified Files

| File | Changes |
|------|---------|
| [extensions/custom-services/langchain_agent/api.py](../../extensions/custom-services/langchain_agent/api.py) | Added A2A module import, initialization, mount |
| [docker-compose.core.yml](../../docker-compose.core.yml) | Added A2A environment variables, config directory mount |

---

## II. A2A Feature Overview

### 2.1 Supported A2A Actions

#### Knowledge Base Related

| Action | Description | Parameters |
|--------|-------------|------------|
| `query_knowledge` | Knowledge base query | query, dataset_ids, limit |
| `rag_chat` | RAG conversation | message, session_id, history_limit |
| `semantic_search` | Semantic search | query, dataset_ids, limit |
| `get_session_history` | Get session history | session_id, limit |

#### Generic MCP Tool Calls (Recommended)

| Action | Description | Parameters |
|--------|-------------|------------|
| `list_mcp_tools` | List all available RAGFlow MCP tools | None |
| `call_mcp_tool` | **Call any RAGFlow MCP tool** | tool_name, arguments |

> **Recommended to use `call_mcp_tool`** - Can call all RAGFlow MCP tools, no need to write separate Handler for each tool

#### Document Writing

| Action | Description | Parameters |
|--------|-------------|------------|
| `write_plan` | Write plan to docs/plans/ | title, content, tags |
| `write_learning` | Write learning notes to docs/learning/ | topic, content, source |

#### System Related

| Action | Description | Parameters |
|--------|-------------|------------|
| `health_check` | Health check | None |

---

### 2.2 Generic MCP Tool Call Examples

`call_mcp_tool` can call any RAGFlow MCP tool:

```bash
# List all available tools
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{"agent_type": "ragflow_agent", "action": "list_mcp_tools", "params": {}}'

# Call ragflow_list_datasets
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-002" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "call_mcp_tool",
    "params": {
      "tool_name": "ragflow_list_datasets",
      "arguments": {"page": 1, "page_size": 10}
    }
  }'

# Call ragflow_web_search
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-003" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "call_mcp_tool",
    "params": {
      "tool_name": "ragflow_web_search",
      "arguments": {"query": "Python async programming"}
    }
  }'

# Call ragflow_doc_add (add document)
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-004" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "call_mcp_tool",
    "params": {
      "tool_name": "ragflow_doc_add",
      "arguments": {
        "dataset_ids": ["dataset1"],
        "name": "Test Document.pdf",
        "url": "https://example.com/doc.pdf"
      }
    }
  }'
```

### 2.2 A2A Call Example

```bash
# Basic call format
curl -X POST http://ragflow-agent:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: req-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "query_knowledge",
    "params": {
      "query": "How to use Python?",
      "limit": 5
    }
  }'
```

---

## III. Deployment Steps

### 3.1 Prepare Environment Variables

```bash
# Load A2A environment variables
source .env.a2a

# Or set manually
export A2A_AGENT_ID=ragflow_agent
export A2A_API_KEY=sk_a2a_ragflow_agent_dev
export A2A_CONFIG_PATH=/app/config/agents.yaml
```

### 3.2 Start Services

```bash
# Build and start
docker compose -f docker-compose.core.yml up -d --build

# View logs
docker compose -f docker-compose.core.yml logs -f langchain-agent
```

### 3.3 Run Tests

```bash
# Run automated tests
./scripts/test_a2a.sh

# Manual health check
curl http://localhost:8008/a2a/health

# Manual A2A call
curl -X POST http://localhost:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: test-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{"agent_type": "ragflow_agent", "action": "health_check", "params": {}}'
```

---

## IV. Configuration Instructions

### 4.1 Agent Configuration File (config/agents.yaml)

```yaml
agents:
  ragflow_agent:
    name: "RAGFlow Agent"
    host: "ragflow-agent"
    port: 8008
    api_key: "sk_a2a_ragflow_agent_dev"  # Must match A2A_API_KEY
    capabilities:
      - "knowledge_retrieval"
      - "rag_chat"

acl:
  agent_b:
    - "ragflow_agent"  # Allow agent_b to call ragflow_agent
```

### 4.2 Environment Variables

| Variable | Description | Default Value |
|----------|-------------|---------------|
| `A2A_AGENT_ID` | Current Agent ID | `ragflow_agent` |
| `A2A_API_KEY` | Current Agent API Key | `sk_a2a_ragflow_agent_dev` |
| `A2A_CONFIG_PATH` | Configuration file path | `/app/config/agents.yaml` |

---

## V. Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                    Other Agents (Agent B/C)                     │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             │ HTTP POST /a2a/call
                             │ X-Agent-API-Key, X-Request-ID, X-Caller-Agent
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    RAGFlow Agent (This Agent)                   │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  FastAPI App (api.py)                                       ││
│  │  ├── /health                                                ││
│  │  ├── /chat                                                  ││
│  │  ├── /agent                                                 ││
│  │  └── /a2a/*  ← A2A Server (extensions/a2a/server.py)       ││
│  └─────────────────────────────────────────────────────────────┘│
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  A2A Handlers (a2a_handlers.py)                             ││
│  │  ├── query_knowledge    → RAGFlow MCP                       ││
│  │  ├── rag_chat           → EnhancedTrueAgent                ││
│  │  ├── semantic_search    → RAGFlow MCP                       ││
│  │  └── get_session_history → Supabase Memory                 ││
│  └─────────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────┘
```

---

## VI. Troubleshooting

### Issue 1: A2A Health Check Failed

```bash
# Check if service is running
docker compose -f docker-compose.core.yml ps

# Check logs
docker compose -f docker-compose.core.yml logs langchain-agent
```

### Issue 2: A2A Call Returns 401

- Check if API Key in `config/agents.yaml` matches `X-Agent-API-Key` header
- Check caller's `api_key` configuration

### Issue 3: A2A Call Returns 403

- Check ACL configuration in `config/agents.yaml`
- Ensure caller Agent ID is in the `can_call` list

### Issue 4: Handler Not Found

- Check log for "Registered A2A handler" information
- Confirm action name spelling is correct

---

## VII. Security Recommendations

1. **Production Environment**: Change default API Key to strong password
2. **ACL Configuration**: Only allow trusted Agents to call each other
3. **Network Isolation**: A2A communication should be on internal network
4. **Log Monitoring**: Enable structured logging for all A2A calls

---

## VIII. Future Extensions

- [ ] Add distributed tracing (Trace-ID)
- [ ] Add Prometheus metrics
- [ ] Implement service discovery (Consul/etcd)
- [ ] Add more Actions

---

> **Deployment Complete**: 2026-05-07
>
> **Maintenance Documentation**: [docs/plans/A2A_INTEGRATION_PLAN.md](A2A_INTEGRATION_PLAN.md)
