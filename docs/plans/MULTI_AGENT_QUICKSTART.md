# Multi-Agent Quick Start Guide

> This guide helps you quickly deploy and test the Multi-Agent system
>
> Estimated time: 30 minutes

---

## Prerequisites

- Docker and Docker Compose installed
- Python 3.10+ (for local development)
- OpenRouter or OpenAI API Key available

---

## Step 1: Configure Environment Variables

```bash
# Copy environment variable template
cp .env.production.example .env.production

# Edit and fill in required configuration
nano .env.production
```

**Minimum required configuration**:
```bash
# Generate API Keys
API_KEY_INTERNAL=sk_internal_$(openssl rand -hex 16)
API_KEY_EXTERNAL=sk_external_$(openssl rand -hex 16)
API_KEY_WEB=sk_web_$(openssl rand -hex 16)

# Database password
DB_PASSWORD=your_secure_password

# LLM API Key
OPENROUTER_API_KEY=your_openrouter_key
```

---

## Step 2: Start Core Services

```bash
# Load environment variables
source .env.production

# Start core components
docker-compose -f docker-compose.core.yml up -d

# View logs
docker-compose -f docker-compose.core.yml logs -f langchain-agent
```

**Verify services**:
```bash
# Health check
curl http://localhost:8008/health

# Expected output:
# {
#   "status": "healthy",
#   "version": "2.0.0",
#   "agents_available": ["rag_agent", "code_agent", "data_agent"]
# }
```

---

## Step 3: Test V1 API (Backward Compatible)

```bash
curl -X POST http://localhost:8008/v1/chat \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "test-session-001",
    "message": "Hello, please introduce yourself"
  }'
```

---

## Step 4: Test V2 Multi-Agent API

### 4.1 Internal System Call

```bash
curl -X POST http://localhost:8008/v2/agent \
  -H "X-API-Key: ${API_KEY_INTERNAL}" \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "rag",
    "payload": {
      "message": "Query relevant information from knowledge base"
    },
    "session_id": "internal-session-001"
  }'
```

### 4.2 External API Call

```bash
curl -X POST http://localhost:8008/v2/agent \
  -H "X-API-Key: ${API_KEY_EXTERNAL}" \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "code",
    "payload": {
      "message": "Write a quicksort algorithm in Python",
      "language": "python"
    },
    "session_id": "external-session-001",
    "callback_url": "http://your-server/callback"
  }'
```

### 4.3 List Available Agents

```bash
curl http://localhost:8008/v2/agents \
  -H "X-API-Key: ${API_KEY_INTERNAL}"
```

---

## Step 5: Test Request Tracking

```bash
# Install Supabase Python client
pip install supabase

# Create test script
cat > test_tracker.py << 'EOF'
import asyncio
from extensions.orchestration import AgentRequest, AgentSource
from extensions.orchestration.tracker import InMemoryTracker

async def main():
    tracker = InMemoryTracker()

    # Create and track request
    request = AgentRequest(
        source=AgentSource.INTERNAL_SYSTEM,
        task_type="rag",
        payload={"message": "Test message"},
        session_id="test-session",
    )

    await tracker.track_request(request)
    print(f"Tracked request: {request.request_id}")

    # Get request status
    tracked = await tracker.get_request(request.request_id)
    print(f"Request status: {tracked['status']}")

    # Get session history
    history = await tracker.get_session_history("test-session")
    print(f"Session history: {len(history)} requests")

    # Get metrics
    metrics = await tracker.get_metrics()
    print(f"Metrics: {metrics}")

asyncio.run(main())
EOF

python test_tracker.py
```

---

## Step 6: Run Integration Tests

```bash
# Install test dependencies
pip install pytest pytest-asyncio

# Run tests
pytest tests/test_multi_agent/ -v
```

---

## Multi-Agent Request Flow Diagram

```
┌─────────────┐
│   Client    │
└──────┬──────┘
       │ HTTP POST /v2/agent
       │ X-API-Key: sk_xxx
       ▼
┌─────────────────────────────────────────────────┐
│              API Gateway (FastAPI)              │
│  ┌────────────────────────────────────────────┐ │
│  │  1. Verify API Key → Identify source       │ │
│  │  2. Create AgentRequest                    │ │
│  └────────────────────────────────────────────┘ │
└──────────────────┬──────────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────────┐
│              Router Agent (LangGraph)           │
│  ┌────────────────────────────────────────────┐ │
│  │  1. identify_source: Analyze request source│ │
│  │  2. route_decision: Decide handling strategy│ │
│  │     - Simple request → handle_directly      │ │
│  │     - Complex request → delegate_to_agent   │ │
│  └────────────────────────────────────────────┘ │
└──────────────────┬──────────────────────────────┘
                   │
         ┌─────────┴─────────┐
         ▼                   ▼
┌──────────────┐    ┌──────────────┐
│ RAG Agent    │    │ Code Agent   │
│ (Knowledge)  │    │ (Code)       │
└──────┬───────┘    └──────┬───────┘
       │                   │
       └─────────┬─────────┘
                 ▼
┌─────────────────────────────────────────────────┐
│          ResponseHandler + Tracker              │
│  ┌────────────────────────────────────────────┐ │
│  │  1. Format response (by source)            │ │
│  │  2. Send callback (if callback_url exists) │ │
│  │  3. Log to database (Supabase/PostgreSQL)  │ │
│  └────────────────────────────────────────────┘ │
└──────────────────┬──────────────────────────────┘
                   │
                   ▼
┌─────────────┐
│   Client    │
│  (Response) │
└─────────────┘
```

---

## Troubleshooting

### Issue 1: API returns 403 Forbidden

**Cause**: Invalid API Key

**Solution**:
```bash
# Check if API Key is correct
echo $API_KEY_INTERNAL

# Confirm Header format (must be X-API-Key)
curl -H "X-API-Key: $API_KEY_INTERNAL" http://localhost:8008/health
```

### Issue 2: Agent returns "failed" status

**Cause**: Invalid LLM API Key or network issues

**Solution**:
```bash
# Check LLM configuration
docker-compose -f docker-compose.core.yml exec langchain-agent env | grep OPENROUTER

# View detailed logs
docker-compose -f docker-compose.core.yml logs langchain-agent | tail -50
```

### Issue 3: Database connection failed

**Cause**: PostgreSQL not ready

**Solution**:
```bash
# Check PostgreSQL status
docker-compose -f docker-compose.core.yml ps postgres

# Wait for database to be ready
docker-compose -f docker-compose.core.yml exec postgres pg_isready -U agent
```

---

## Next Steps

1. **Read full documentation**: [MULTI_AGENT_DEPLOYMENT_PLAN.md](./MULTI_AGENT_DEPLOYMENT_PLAN.md)
2. **Configure Supabase**: For request tracking and session management
3. **Add custom Agent**: Refer to `multi_agent_wrapper.py` to add your specialized Agent
4. **Deploy to production**: Configure HTTPS, monitoring, and backup

---

## API Endpoint Quick Reference

| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/health` | GET | None | Health check |
| `/v1/chat` | POST | None | V1 compatible API |
| `/v2/agent` | POST | X-API-Key | Multi-Agent unified entry |
| `/v2/agents` | GET | X-API-Key | List available agents |
| `/ws/{session_id}` | WS | None | WebSocket real-time communication |

---

## File Structure

```
agents_memory/
├── docker-compose.core.yml          # Core services orchestration
├── .env.production.example          # Environment variable template
├── extensions/
│   ├── orchestration/               # Multi-Agent orchestration layer
│   │   ├── __init__.py
│   │   ├── models.py                # Request/response models
│   │   ├── registry.py              # Agent registry
│   │   ├── router.py                # Router Agent
│   │   ├── response_handler.py      # Response handler
│   │   └── tracker.py               # Request tracker
│   └── custom-services/
│       └── langchain_agent/
│           ├── api_v2.py            # V2 API service
│           └── multi_agent_wrapper.py # Agent wrapper
├── scripts/
│   └── init-db.sql                  # Database initialization
├── tests/
│   └── test_multi_agent/
│       └── test_integration.py      # Integration tests
└── docs/
    ├── MULTI_AGENT_DEPLOYMENT_PLAN.md  # Full deployment plan
    └── DEPLOYMENT_CHECKLIST.md         # Deployment checklist
```

---

> Having issues? Check [deployment plan](./MULTI_AGENT_DEPLOYMENT_PLAN.md) or submit an Issue
