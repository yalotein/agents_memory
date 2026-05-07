# agents_memory Multi-Agent A2A Communication Plan

> Multi-Agent interaction solution based on Agent-to-Agent (A2A) direct communication
>
> Scenario: Direct communication between multiple Agents without central Orchestrator
>
> Created: 2026-05-01
>
> Updated: 2026-05-07

---

## Table of Contents

1. [Scenario Confirmation](#1-scenario-confirmation)
2. [A2A Communication Protocol Design](#2-a2a-communication-protocol-design)
3. [System Architecture Design](#3-system-architecture-design)
4. [Service Registration and Discovery](#4-service-registration-and-discovery)
5. [Deployment Plan](#5-deployment-plan)
6. [Implementation Steps](#6-implementation-steps)

---

## 1. Scenario Confirmation

### 1.1 Current Scenario: A2A Direct Communication

```
                    External Request (HTTP/API Key)
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                      Entry Agent (Gateway)                  │
│  - API Key Authentication                                     │
│  - User Identification (JWT)                                 │
│  - Request Logging                                           │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
        ┌─────────────────────────────────────────┐
        │          A2A Communication Layer (P2P)  │
        │  ┌─────────┐    ┌─────────┐    ┌─────────┐
        │  │ Agent A │◄──►│ Agent B │◄──►│ Agent C │
        │  └─────────┘    └─────────┘    └─────────┘
        │       ▲              ▲              ▲
        │       └──────────────┴──────────────┘
        │        Direct Agent-to-Agent calls
        └─────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    Shared Infrastructure                    │
│  - PostgreSQL + pgvector (Vector storage)                    │
│  - Redis (Cache/Distributed locks)                           │
│  - MinIO (Object storage)                                    │
└─────────────────────────────────────────────────────────────┘
```

### 1.2 Core Requirements (Based on Checklist)

| Requirement | Description | Priority |
|-------------|-------------|----------|
| **A2A Communication** | Direct HTTP calls between Agents | P0 |
| **Service Registration** | Config file registration of Agent addresses | P0 |
| **API Authentication** | API Key + JWT | P0 |
| **Structured Logging** | Agent call chain logs | P1 |
| **Internal Network** | http://192.168.x.x | P0 |

### 1.3 A2A vs Orchestrator Comparison

| Feature | A2A Direct Communication | Orchestrator |
|---------|-------------------------|--------------|
| **Latency** | Low (direct call) | Medium (through center) |
| **Complexity** | Simple | Complex |
| **Scalability** | Horizontal scaling | Central bottleneck |
| **Observability** | Distributed tracing | Centralized tracing |
| **Use Case** | Frequent Agent interaction | Unified entry routing |

---

## 2. A2A Communication Protocol Design

### 2.1 Communication Method Selection

Based on Checklist analysis, using **direct HTTP calls**:

```
┌─────────────────┐                  ┌─────────────────┐
│   Agent A       │                  │   Agent B       │
│  :8008          │                  │  :8009          │
│                 │                  │                 │
│  ┌───────────┐  │   HTTP POST      │  ┌───────────┐  │
│  │  A2A      │  │ ────────────────▶ │  │  A2A      │  │
│  │  Client   │  │   /a2a/call      │  │  Server   │  │
│  └───────────┘  │                  │  └───────────┘  │
└─────────────────┘                  └─────────────────┘
```

**Rationale**:
- Internal network, low latency (< 5ms)
- No need for additional MQ components
- Synchronous calls are simple and intuitive
- Easy to debug and monitor

### 2.2 A2A Message Protocol

#### 2.2.1 Request Format

```python
# Agent A → Agent B
POST http://agent-b:8009/a2a/call
Headers:
  X-Agent-API-Key: sk_agent_a_xxx
  X-Request-ID: uuid-xxx
  X-Caller-Agent: agent_a
  X-Trace-ID: trace-xxx  # Distributed tracing

Body:
{
    "agent_type": "agent_b",
    "action": "query_knowledge",
    "params": {
        "query": "Search query",
        "limit": 10
    },
    "context": {
        "user_id": "user-123",
        "session_id": "session-456",
        "source_request_id": "original-uuid"
    }
}
```

#### 2.2.2 Response Format

```python
# Agent B → Agent A
{
    "request_id": "uuid-xxx",
    "status": "success",  # or "failed"
    "data": {
        "results": [...],
        "agent_metadata": {...}
    },
    "error": null,
    "trace_id": "trace-xxx"
}
```

### 2.3 A2A Communication Patterns

```
┌─────────────────────────────────────────────────────────────────┐
│                    A2A Communication Patterns                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Pattern 1: Synchronous Call                                   │
│  ┌────────┐                              ┌────────┐            │
│  │ AgentA │───HTTP POST──/a2a/call─────▶│ AgentB │            │
│  └────────┘                              └────────┘            │
│       │                                         │              │
│       │◀────────────HTTP Response──────────────│              │
│                                                                 │
│  Pattern 2: Asynchronous Call (via Redis)                       │
│  ┌────────┐      ┌─────────┐        ┌────────┐                │
│  │ AgentA │───▶  │  Redis  │───▶    │ AgentB │                │
│  └────────┘      │  Queue  │        └────────┘                │
│                      └───▲───────┘                            │
│  AgentA polls/callback                                         │
│                                                                 │
│  Pattern 3: Cascade Call                                       │
│  ┌────────┐    ┌────────┐    ┌────────┐                      │
│  │ AgentA │───▶│ AgentB │───▶│ AgentC │                      │
│  └────────┘    └────────┘    └────────┘                      │
│       │             │             │                           │
│       └─────────────┴─────────────┘                           │
│                     Result aggregation                         │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### 2.4 Error Handling

```python
class A2AErrorCode(int, Enum):
    TIMEOUT = 408
    AGENT_NOT_FOUND = 404
    INVALID_REQUEST = 400
    RATE_LIMITED = 429
    INTERNAL_ERROR = 500
```

### 2.5 Security Authentication

```python
# Agent-to-Agent API Key generation
AGENT_API_KEYS = {
    "agent_a": "sk_a2a_agent_a_xxx",
    "agent_b": "sk_a2a_agent_b_xxx",
    "agent_c": "sk_a2a_agent_c_xxx",
}

# Each Agent can only call authorized Agents
AGENT_ACL = {
    "agent_a": ["agent_b", "agent_c"],
    "agent_b": ["agent_a"],
    "agent_c": ["agent_a"],
}
```

---

## 3. System Architecture Design

### 3.1 Overall Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Multi-Agent A2A System                              │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────────┐      ┌──────────────┐      ┌──────────────┐              │
│  │ System A     │      │ System B     │      │ Web UI       │              │
│  │ (system_a)   │      │ (system_b)   │      │ (web_ui)     │              │
│  └──────┬───────┘      └──────┬───────┘      └──────┬───────┘              │
│         │                     │                     │                       │
│         │ HTTP POST           │ HTTP POST           │ HTTP POST            │
│         │ X-API-Key           │ X-API-Key           │ X-JWT                │
│         │                     │                     │                       │
│         └─────────────────────┼─────────────────────┘                       │
│                               ▼                                             │
│  ┌──────────────────────────────────────────────────────────────────────┐   │
│  │                      Gateway Agent (Entry)                           │   │
│  │  - API Key Authentication                                              │   │
│  │  - JWT User Identification                                             │   │
│  │  - Request Logging                                                     │   │
│  │  - Initial Task Distribution (optional)                               │   │
│  └──────────────────────────────────────────────────────────────────────┘   │
│                               │                                             │
│                               ▼                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                       A2A Network (P2P)                             │   │
│  │                                                                      │   │
│  │    ┌───────────────┐              ┌───────────────┐                  │   │
│  │    │ RAGFlow Agent │◄────────────►│   Agent B     │                  │   │
│  │    │   :8008       │              │   :8009       │                  │   │
│  │    │ Knowledge     │              │   Other       │                  │   │
│  │    └───────────────┘              └───────────────┘                  │   │
│  │           │                              │                            │   │
│  │           │         ┌───────────────┐     │                            │   │
│  │           └────────►│   Agent C     │◄────┘                            │   │
│  │                     │   :8010       │                                  │   │
│  │                     │   Other       │                                  │   │
│  │                     └───────────────┘                                  │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                              Infrastructure Layer                          │
│                                                                             │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐         │
│  │ PostgreSQL  │  │  Supabase   │  │    Redis    │  │    MinIO    │         │
│  │ + pgvector  │  │  (User Auth) │  │ (Cache/Queue)│  │ (Object Store)│         │
│  │   :5432     │  │   :8000     │  │   :6379     │  │   :9000     │         │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘         │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 3.2 A2A Communication Flow

```
Scenario: Agent A needs to call Agent B's capability

┌─────────────┐                          ┌─────────────┐
│   Agent A   │                          │   Agent B   │
│  (Caller)   │                          │  (Callee)   │
└──────┬──────┘                          └──────┬──────┘
       │                                        │
       │ 1. Check local config, get Agent B address
       │    agent_registry.get("agent_b")
       │    → "http://agent-b:8009"
       │                                        │
       │ 2. Build A2A request
       │    - X-Agent-API-Key: sk_a2a_agent_a
       │    - X-Request-ID: uuid
       │    - X-Trace-ID: trace_id
       │                                        │
       │ 3. HTTP POST → /a2a/call ─────────────▶│
       │                                        │
       │                                        │ 4. Verify API Key
       │                                        │ 5. Process request
       │                                        │ 6. Log request
       │                                        │
       │ 7. ◀────────── HTTP Response ─────────│
       │    { status, data, trace_id }
       │                                        │
       │ 8. Log call
       │ 9. Continue processing/return result
```

### 3.3 Integration with Existing Code

```
┌─────────────────────────────────────────────────────────────┐
│                   Your Existing Code                        │
├─────────────────────────────────────────────────────────────┤
│  EnhancedTrueAgent                                          │
│  ├── LangGraph StateGraph                                   │
│  ├── RAGFlow MCP Client                                     │
│  ├── Supabase RLS Memory                                    │
│  └── Tool: build_ragflow_langchain_tools()                  │
└─────────────────────────────────────────────────────────────┘
                              │
                              │ Add A2A capability
                              ▼
┌─────────────────────────────────────────────────────────────┐
│              RAGFlowAgent (Extended)                         │
│  ├── Original functionality unchanged                        │
│  ├── + A2A Server (/a2a/call endpoint)                      │
│  ├── + A2A Client (call other Agents)                       │
│  └── + Agent Registry (service discovery)                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 4. Service Registration and Discovery

### 4.1 Configuration File Registration

Based on Checklist (single machine internal deployment), using configuration file:

```yaml
# config/agents.yaml
agents:
  ragflow_agent:
    name: "RAGFlow Agent"
    host: "ragflow-agent"
    port: 8008
    protocol: "http"
    capabilities:
      - "knowledge_retrieval"
      - "rag_chat"
    api_key: "sk_a2a_ragflow_xxx"
    health_check: "/health"

  agent_b:
    name: "Agent B"
    host: "agent-b"
    port: 8009
    protocol: "http"
    capabilities:
      - "data_analysis"
      - "report_generation"
    api_key: "sk_a2a_agent_b_xxx"
    health_check: "/health"

  agent_c:
    name: "Agent C"
    host: "agent-c"
    port: 8010
    protocol: "http"
    capabilities:
      - "code_execution"
      - "api_call"
    api_key: "sk_a2a_agent_c_xxx"
    health_check: "/health"

# ACL defines which Agents can call which Agents
acl:
  ragflow_agent:
    can_call: ["agent_b", "agent_c"]
  agent_b:
    can_call: ["ragflow_agent"]
  agent_c:
    can_call: ["ragflow_agent", "agent_b"]
```

### 4.2 AgentRegistry Implementation

```python
# extensions/a2a/agent_registry.py
from typing import Dict, List, Optional
import yaml
from pathlib import Path

class AgentInfo(BaseModel):
    """Agent information"""
    name: str
    host: str
    port: int
    protocol: str = "http"
    capabilities: List[str] = []
    api_key: str
    health_check: str = "/health"

    @property
    def base_url(self) -> str:
        return f"{self.protocol}://{self.host}:{self.port}"

class AgentRegistry:
    """Agent registry (configuration file mode)"""

    def __init__(self, config_path: str = "config/agents.yaml"):
        self.config_path = Path(config_path)
        self.agents: Dict[str, AgentInfo] = {}
        self.acl: Dict[str, List[str]] = {}
        self._load_config()

    def _load_config(self):
        """Load configuration file"""
        with open(self.config_path) as f:
            config = yaml.safe_load(f)

        for agent_id, agent_config in config.get("agents", {}).items():
            self.agents[agent_id] = AgentInfo(**agent_config)

        self.acl = config.get("acl", {})

    def get(self, agent_id: str) -> Optional[AgentInfo]:
        """Get Agent information"""
        return self.agents.get(agent_id)

    def list_all(self) -> Dict[str, AgentInfo]:
        """List all Agents"""
        return self.agents.copy()

    def can_call(self, caller: str, callee: str) -> bool:
        """Check if caller can call callee"""
        allowed = self.acl.get(caller, [])
        return callee in allowed or "*" in allowed

    def find_by_capability(self, capability: str) -> List[str]:
        """Find Agents by capability"""
        return [
            agent_id
            for agent_id, info in self.agents.items()
            if capability in info.capabilities
        ]

    def reload(self):
        """Reload configuration"""
        self._load_config()
```

### 4.3 External Request Protocol (System → Gateway Agent)

```python
# HTTP POST /chat
# Headers:
#   X-API-Key: sk_system_a_xxx (for identifying source system)
#   X-JWT: eyJ... (optional, for identifying user)

{
    # Target Agent type
    "agent_type": "ragflow",

    # User message
    "message": "Query information from knowledge base",

    # Optional parameters
    "history_limit": 20,
    "debug": false,
}
```

### 4.4 Source System Identification

| X-API-Key Prefix | source_system | Description |
|-----------------|---------------|-------------|
| `sk_system_a_` | `system_a` | Internal system A |
| `sk_system_b_` | `system_b` | Internal system B |
| `sk_external_` | `external_api` | External API call |
| `sk_web_` | `web_ui` | Web frontend |

---

## 5. Deployment Plan

### 5.1 Deployment Components

| Component | Status | Description |
|-----------|--------|-------------|
| **RAGFlow Agent** | ✅ Complete | Existing EnhancedTrueAgent |
| **A2A Server** | 🔄 To develop | `/a2a/call` endpoint |
| **A2A Client** | 🔄 To develop | Client for calling other Agents |
| **Agent Registry** | 🔄 To develop | Configuration file service discovery |
| **Structured Logging** | 🔄 To develop | Agent call chain logs |

### 5.2 Deployment Phases

#### Phase 1: A2A Communication Core (Week 1)

```
Goal: Implement direct Agent-to-Agent communication
```

| Task | Description | Priority |
|------|-------------|----------|
| Create A2A protocol models | Define A2ARequest/A2AResponse | P0 |
| Implement A2A Server | `/a2a/call` endpoint | P0 |
| Implement A2A Client | HTTP calls to other Agents | P0 |
| Implement AgentRegistry | Configuration file service discovery | P0 |
| Implement API Key authentication | Agent-to-Agent authentication | P0 |

#### Phase 2: Logging and Monitoring (Week 2)

```
Goal: Improve observability
```

| Task | Description | Priority |
|------|-------------|----------|
| Implement structured logging | Log A2A call chains | P1 |
| Implement health checks | `/health` endpoint | P1 |
| Implement distributed tracing | Trace-ID propagation | P2 |

### 5.3 Docker Compose Configuration

```yaml
# docker-compose.a2a.yml
version: '3.8'

services:
  # RAGFlow Agent (existing)
  ragflow-agent:
    build: ./extensions/custom-services/langchain_agent
    ports:
      - "8008:8008"
    environment:
      - DATABASE_URL=postgresql://agent:password@postgres:5432/agents_db
      - REDIS_URL=redis://redis:6379
      - SUPABASE_URL=${SUPABASE_URL}
      - SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
      - A2A_AGENT_ID=ragflow_agent
      - A2A_API_KEY=sk_a2a_ragflow_xxx
      - A2A_CONFIG_PATH=/app/config/agents.yaml
    volumes:
      - ./extensions/custom-services/langchain_agent:/app
      - ./config:/app/config:ro
    depends_on:
      - postgres
      - redis
    restart: unless-stopped
    networks:
      - a2a-network

  # Agent B (example)
  agent-b:
    build: ./extensions/agents/agent_b
    ports:
      - "8009:8009"
    environment:
      - A2A_AGENT_ID=agent_b
      - A2A_API_KEY=sk_a2a_agent_b_xxx
      - A2A_CONFIG_PATH=/app/config/agents.yaml
    volumes:
      - ./config:/app/config:ro
    restart: unless-stopped
    networks:
      - a2a-network

  # PostgreSQL
  postgres:
    image: pgvector/pgvector:pg16
    ports:
      - "5432:5432"
    environment:
      - POSTGRES_USER=agent
      - POSTGRES_PASSWORD=password
      - POSTGRES_DB=agents_db
    volumes:
      - postgres_data:/var/lib/postgresql/data
    restart: unless-stopped
    networks:
      - a2a-network

  # Redis
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    volumes:
      - redis_data:/data
    restart: unless-stopped
    networks:
      - a2a-network

networks:
  a2a-network:
    driver: bridge

volumes:
  postgres_data:
  redis_data:
```

### 5.4 Network Architecture

```
Internal network deployment (192.168.x.x)

                    ┌─────────────────┐
                    │   Docker Network │
                    │  a2a-network    │
                    └────────┬────────┘
                             │
        ┌────────────────────┼────────────────────┐
        │                    │                    │
        ▼                    ▼                    ▼
┌───────────────┐    ┌───────────────┐    ┌───────────────┐
│ RAGFlow Agent │    │   Agent B     │    │   Agent C     │
│ ragflow-agent │    │   agent-b     │    │   agent-c     │
│ :8008         │    │ :8009         │    │ :8010         │
└───────────────┘    └───────────────┘    └───────────────┘
        │                    │                    │
        └────────────────────┼────────────────────┘
                             ▼
                    ┌───────────────┐
                    │  PostgreSQL   │
                    │  :5432        │
                    │  Redis :6379  │
                    └───────────────┘
```

### 5.5 API Key Authentication Scheme

```python
# Simple API Key authentication middleware
from fastapi import Security, HTTPException
from fastapi.security import APIKeyHeader

API_KEY_HEADER = APIKeyHeader(name="X-API-Key")

# Stored in Redis or environment variables
VALID_API_KEYS = {
    "internal_system": "sk_internal_xxxxx",
    "external_api": "sk_external_xxxxx",
    "web_ui": "sk_web_xxxxx",
}

async def verify_api_key(api_key: str = Security(API_KEY_HEADER)):
    """Verify API Key and return source type"""
    for source, key in VALID_API_KEYS.items():
        if api_key == key:
            return source
    raise HTTPException(status_code=403, detail="Invalid API Key")

# Usage
@app.post("/agent")
async def agent_endpoint(
    request: AgentRequest,
    source: str = Depends(verify_api_key)
):
    # source automatically identified as request source
    ...
```

---

## 6. Implementation Steps

### 6.1 Step 1: Create A2A Protocol Models

**File**: `extensions/a2a/models.py`

```python
from pydantic import BaseModel, Field
from typing import Optional, Any, Dict
from datetime import datetime, timezone
from uuid import uuid4

class A2ARequest(BaseModel):
    """A2A request"""
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    agent_type: str  # Target Agent type
    action: str  # Action to execute
    params: Dict[str, Any] = Field(default_factory=dict)
    context: Dict[str, Any] = Field(default_factory=dict)

class A2AResponse(BaseModel):
    """A2A response"""
    request_id: str
    status: str  # "success", "failed"
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    trace_id: Optional[str] = None
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
```

### 6.2 Step 2: Implement A2A Server

**File**: `extensions/a2a/server.py`

```python
from fastapi import FastAPI, Header, HTTPException
from .models import A2ARequest, A2AResponse
from .registry import AgentRegistry
import structlog

logger = structlog.get_logger()
app = FastAPI()
registry = AgentRegistry()

@app.post("/a2a/call")
async def a2a_call(
    request: A2ARequest,
    agent_api_key: str = Header(..., alias="X-Agent-API-Key"),
    request_id: str = Header(..., alias="X-Request-ID"),
    caller_agent: str = Header(..., alias="X-Caller-Agent"),
    trace_id: Optional[str] = Header(None, alias="X-Trace-ID"),
):
    """Handle A2A calls from other Agents"""
    # 1. Verify API Key
    if not _verify_agent_api_key(caller_agent, agent_api_key):
        logger.warning("Invalid A2A API Key", caller=caller_agent)
        raise HTTPException(status_code=401, detail="Invalid API Key")

    # 2. Check ACL
    if not registry.can_call(caller_agent, request.agent_type):
        logger.warning("ACL denied", caller=caller_agent, callee=request.agent_type)
        raise HTTPException(status_code=403, detail="Not allowed to call this agent")

    # 3. Log call
    logger.info(
        "A2A call",
        caller=caller_agent,
        callee=request.agent_type,
        action=request.action,
        request_id=request_id,
        trace_id=trace_id,
    )

    # 4. Process request
    try:
        result = await _handle_a2a_request(request)
        return A2AResponse(
            request_id=request_id,
            status="success",
            data=result,
            trace_id=trace_id,
        )
    except Exception as e:
        logger.error("A2A call failed", error=str(e))
        return A2AResponse(
            request_id=request_id,
            status="failed",
            error=str(e),
            trace_id=trace_id,
        )

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "agent_id": registry.my_agent_id}
```

### 6.3 Step 3: Implement A2A Client

**File**: `extensions/a2a/client.py`

```python
import httpx
from .models import A2ARequest, A2AResponse
from .registry import AgentRegistry
import structlog

logger = structlog.get_logger()

class A2AClient:
    """A2A client - for calling other Agents"""

    def __init__(
        self,
        my_agent_id: str,
        my_api_key: str,
        registry: AgentRegistry,
    ):
        self.my_agent_id = my_agent_id
        self.my_api_key = my_api_key
        self.registry = registry
        self.http_client = httpx.AsyncClient(timeout=30.0)

    async def call(
        self,
        target_agent: str,
        action: str,
        params: dict,
        context: dict = None,
    ) -> A2AResponse:
        """Call another Agent"""
        # 1. Get target Agent info
        target_info = self.registry.get(target_agent)
        if not target_info:
            raise ValueError(f"Agent {target_agent} not found")

        # 2. Check ACL
        if not self.registry.can_call(self.my_agent_id, target_agent):
            raise PermissionError(f"Not allowed to call {target_agent}")

        # 3. Build request
        request = A2ARequest(
            agent_type=target_agent,
            action=action,
            params=params,
            context=context or {},
        )

        # 4. Send request
        url = f"{target_info.base_url}/a2a/call"
        headers = {
            "X-Agent-API-Key": self.my_api_key,
            "X-Request-ID": request.request_id,
            "X-Caller-Agent": self.my_agent_id,
        }

        logger.info(
            "Calling agent",
            target=target_agent,
            action=action,
            request_id=request.request_id,
        )

        response = await self.http_client.post(
            url,
            json=request.model_dump(),
            headers=headers,
        )

        return A2AResponse(**response.json())
```

### 6.4 Step 4: Integrate into Existing Agent

**File**: `extensions/custom-services/langchain_agent/enhanced_agent_runner.py`

```python
from extensions.a2a.server import app as a2a_app
from extensions.a2a.client import A2AClient
from extensions.a2a.registry import AgentRegistry

# Initialize A2A components
registry = AgentRegistry()
a2a_client = A2AClient(
    my_agent_id="ragflow_agent",
    my_api_key=os.getenv("A2A_API_KEY"),
    registry=registry,
)

# Mount A2A endpoint to main application
mount_app("/a2a", a2a_app)

# Add A2A calling capability to Agent tools
@tool
async def call_other_agent(
    agent_name: str,
    action: str,
    params: str,
) -> str:
    """Call another Agent

    Args:
        agent_name: Target Agent name
        action: Action to execute
        params: Parameters (JSON string)

    Returns:
        Call result
    """
    result = await a2a_client.call(
        target_agent=agent_name,
        action=action,
        params=json.loads(params),
    )
    return json.dumps(result.model_dump())
```

### 6.5 Step 5: Configuration File

**File**: `config/agents.yaml`

```yaml
agents:
  ragflow_agent:
    name: "RAGFlow Agent"
    host: "ragflow-agent"
    port: 8008
    protocol: "http"
    capabilities:
      - "knowledge_retrieval"
      - "rag_chat"
    api_key: "sk_a2a_ragflow_xxx"
    health_check: "/health"

  agent_b:
    name: "Agent B"
    host: "agent-b"
    port: 8009
    protocol: "http"
    capabilities:
      - "data_analysis"
      - "report_generation"
    api_key: "sk_a2a_agent_b_xxx"
    health_check: "/health"

acl:
  ragflow_agent:
    can_call: ["agent_b"]
  agent_b:
    can_call: ["ragflow_agent"]
```

### 6.6 Test A2A Communication

```bash
# Test Agent A calling Agent B
curl -X POST http://ragflow-agent:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_xxx" \
  -H "X-Request-ID: test-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "query_knowledge",
    "params": {"query": "Test query"}
  }'

# Expected response
{
  "request_id": "test-001",
  "status": "success",
  "data": {...},
  "trace_id": null
}
```

---

## 7. File Structure

```
agents_memory/
├── config/
│   └── agents.yaml                  # Agent configuration file
├── extensions/
│   ├── a2a/                         # A2A communication module
│   │   ├── __init__.py
│   │   ├── models.py                # A2ARequest/A2AResponse
│   │   ├── registry.py              # AgentRegistry
│   │   ├── server.py                # A2A Server (/a2a/call)
│   │   └── client.py                # A2A Client
│   └── custom-services/
│       └── langchain_agent/
│           ├── enhanced_agent_runner.py    # Add A2A integration
│           └── agent_tools.py              # Add call_other_agent tool
├── docker-compose.a2a.yml
└── docs/
    └── plans/
        └── MULTI_AGENT_DEPLOYMENT_PLAN.md
```

---

## 8. A2A vs Orchestrator Comparison

| Feature | A2A Direct Communication | Orchestrator |
|---------|-------------------------|--------------|
| **Latency** | Low (direct call) | Medium (through center) |
| **Complexity** | Simple | Complex |
| **Scalability** | Horizontal scaling | Central bottleneck |
| **Observability** | Distributed tracing | Centralized tracing |
| **Use Case** | Frequent Agent interaction | Unified entry routing |
| **Implementation Priority** | **Current implementation** | Later optional |

---

## 9. Future Extension: Adding Orchestrator

When business needs unified entry, request tracking, callbacks, etc., you can add Orchestrator on top of A2A:

```
External System → Orchestrator (optional) → Gateway Agent → A2A Network → Other Agents
```

Orchestrator will be an **optional component**, coexisting with A2A:
- External request → Orchestrator → Gateway Agent → A2A
- Agent-to-Agent → Direct A2A communication

---

> **Document Maintenance**: Please update this document during implementation
>
> **Last Updated**: 2026-05-07
>
> **Next Step**: Start implementing A2A communication module (`extensions/a2a/`)
