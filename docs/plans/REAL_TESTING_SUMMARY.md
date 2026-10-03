# Complete Guide to Real-Environment Testing

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> Last updated: 2024-12-20
> Based on feedback from Teacher Jiding + analysis of the actual code structure

---

## 1. Complete Startup Steps

### 1.1 Start the RAGFlow Backend and MCP Service

```bash
# Enter the RAGFlow directory
cd $RAGFLOW_DIR

# Start the base services (MySQL, Redis, MinIO)
docker compose -f docker/docker-compose-base.yml up -d

# Activate the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# Set PYTHONPATH
export PYTHONPATH=$(pwd)

# Start the backend service (terminal 1)
python api/ragflow_server.py

# Start the MCP service (terminal 2)
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

**Verify the services are running**:
```bash
# Check the RAGFlow backend
curl http://127.0.0.1:9380/v1/system/version

# Check the MCP service
curl http://127.0.0.1:9382/mcp/
```

### 1.2 Start Supabase (for the Memory Layer)

```bash
# Enter the agents_memory directory
cd $REPO_ROOT

# Start the Supabase services
docker compose -f docker/docker-compose.yml up -d supabase_db supabase_auth supabase_rest supabase_realtime

# Wait for the services to be ready
docker compose -f docker/docker-compose.yml ps
```

**Verify Supabase is running**:
```bash
# Check PostgREST
curl http://localhost:3000/

# Check Auth
curl http://localhost:9999/
```

### 1.3 Create the Supabase Table Schema

```bash
# Connect to the Supabase database
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase

# Run the following SQL to create the tables
CREATE TABLE IF NOT EXISTS chat_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Add extra fields for multi-agent memory
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS agent_id TEXT;
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS meeting_id UUID;

CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id);
CREATE INDEX IF NOT EXISTS idx_chat_messages_agent ON chat_messages(agent_id);
```

---

## 2. Obtain Configuration Information

### 2.1 Supabase Configuration

Based on the Docker Compose configuration:

```bash
# Supabase REST API URL
export SUPABASE_URL="http://localhost:3000"

# JWT Secret (used to generate tokens)
export SUPABASE_JWT_SECRET="your-jwt-secret"

# Anon Key (used by PostgREST)
# Obtained from environment variables or default values
export SUPABASE_ANON_KEY="<YOUR_SUPABASE_ANON_KEY>"
```

### 2.2 Generate a JWT Token

```bash
# Use Python to generate a simple test JWT
python3 << 'EOF'
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

secret = "your-jwt-secret"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
EOF
```

**Save the JWT to an environment variable**:
```bash
export JWT="generated-token"
```

### 2.3 RAGFlow Dataset ID

```bash
# Get the dataset list via the RAGFlow API
curl -X POST http://127.0.0.1:9380/v1/kb/list \
  -H "Content-Type: application/json" \
  -d '{
    "page": 1,
    "page_size": 100
  }'

# Extract the dataset ID from the response
export RAGFLOW_DATASET_IDS='["your-dataset-id"]'
```

---

## 3. Start the LangChain Agent

### 3.1 Start a Single Agent

```bash
# Enter the agents_memory directory
cd $REPO_ROOT/extensions/custom_services/langchain_agent

# Activate the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# Set environment variables
export SUPABASE_URL="http://localhost:3000"
export SUPABASE_ANON_KEY="<YOUR_SUPABASE_ANON_KEY>"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["your-dataset-id"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1

# Start the Agent
python -m langchain_agent
```

### 3.2 Start Multiple Agents (for A2A Testing)

```bash
# Agent 1 (terminal 1)
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1
# ... other environment variables as above
python -m langchain_agent

# Agent 2 (terminal 2)
export LANGCHAIN_AGENT_PORT=8009
export A2A_AGENT_ID=ragflow_agent_2
# ... other environment variables as above
python -m langchain_agent

# Agent 3 (terminal 3)
export LANGCHAIN_AGENT_PORT=8010
export A2A_AGENT_ID=ragflow_agent_3
# ... other environment variables as above
python -m langchain_agent
```

---

## 4. Manual Testing Steps

### 4.1 Health Check

```bash
# Check Agent 1
curl http://localhost:8008/health

# Check Agent 2
curl http://localhost:8009/health

# Check Agent 3
curl http://localhost:8010/health
```

### 4.2 View MCP Tools

```bash
curl http://localhost:8008/ragflow/tools
```

### 4.3 Fixed-Path Test (/chat)

```bash
# A valid JWT token is required
JWT="your-jwt-token"

curl -X POST http://localhost:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Hello, please introduce the project architecture",
    "session_id": "test_session_001"
  }'
```

### 4.4 Real Agent Test (/agent)

```bash
curl -X POST http://localhost:8008/agent \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Please help me look up documents related to the multi-agent architecture",
    "session_id": "test_session_002"
  }'
```

### 4.5 A2A Communication Test

```bash
# Agent 1 calls Agent 2
curl -X POST http://localhost:8009/a2a/call \
  -H "X-Agent-API-Key: ragflow-mcp-test-token" \
  -H "X-Caller-Agent: ragflow_agent_1" \
  -H "X-Request-ID: test-001" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent_2",
    "action": "health_check",
    "params": {}
  }'
```

---

## 5. Interactive Testing (a More Manual Approach)

### 5.1 Use Interactive Python

```python
import requests
import json

# Configuration
BASE_URL = "http://localhost:8008"
JWT = "your-jwt-token"

# Send a message
def chat(message, session_id="test"):
    response = requests.post(
        f"{BASE_URL}/chat",
        headers={"Authorization": f"Bearer {JWT}"},
        json={
            "message": message,
            "session_id": session_id
        }
    )
    return response.json()

# Interactive conversation
session_id = "my_session"
while True:
    user_input = input("\nYou: ")
    if user_input.lower() in ['exit', 'quit']:
        break

    result = chat(user_input, session_id)
    print(f"Agent: {result.get('answer', 'Error')}")
```

### 5.2 Check Supabase Records

```bash
# View the chat history
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase -c \
  "SELECT * FROM chat_messages WHERE session_id = 'test_session_001' ORDER BY created_at;"
```

---

## 6. Verify the Memory Layer

### 6.1 Single-Agent Memory Verification

| Step | Action | Expected Result |
|------|------|----------|
| 1 | Send message A | Receive a reply |
| 2 | Send message B (referencing A) | The agent can remember the content of A |
| 3 | Query the database | Both messages are present |

### 6.2 Multi-Agent Shared Memory Verification

| Step | Action | Expected Result |
|------|------|----------|
| 1 | Agent 1 sends a message | Stored in the database |
| 2 | Agent 2 queries the same session | Can see Agent 1's messages |

---

## 7. Troubleshooting

### 7.1 Common Errors

| Error | Cause | Solution |
|------|------|----------|
| 401 Unauthorized | Invalid JWT | Regenerate the JWT |
| 502 Bad Gateway | RAGFlow MCP not started | Start the MCP service |
| 504 Gateway Timeout | MCP timeout | Check the RAGFlow backend |
| Supabase connection failure | Supabase not started | Check the Docker containers |

### 7.2 Check Logs

```bash
# Agent logs
# Check the terminal output

# Supabase logs
docker compose -f docker/docker-compose.yml logs supabase_rest

# RAGFlow logs
# Check the terminal output of the started backend
```

---

## 8. Complete Test Script

```bash
#!/bin/bash
# test_all.sh - complete test script

echo "=== 1. Check service status ==="
curl -s http://localhost:8008/health && echo "✓ Agent 1 OK"
curl -s http://localhost:8009/health && echo "✓ Agent 2 OK"
curl -s http://127.0.0.1:9382/mcp/ > /dev/null && echo "✓ MCP OK"
curl -s http://localhost:3000/ > /dev/null && echo "✓ Supabase OK"

echo ""
echo "=== 2. Test the /chat endpoint ==="
curl -X POST http://localhost:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"message": "Hello", "session_id": "test"}'

echo ""
echo "=== 3. Test A2A communication ==="
curl -X POST http://localhost:8009/a2a/call \
  -H "X-Agent-API-Key: ragflow-mcp-test-token" \
  -H "X-Caller-Agent: ragflow_agent_1" \
  -H "Content-Type: application/json" \
  -d '{"agent_type": "ragflow_agent_2", "action": "health_check", "params": {}}'

echo ""
echo "=== 4. Check database records ==="
docker exec -it agents_memory_supabase_db psql -U postgres -d supabase -c \
  "SELECT COUNT(*) FROM chat_messages;"
```

---

## 9. Next Steps

### 9.1 Features to Implement

- [ ] A2A call logging
- [ ] Trace ID propagation and tracing
- [ ] Multi-agent shared memory mechanism
- [ ] /a2a/skills endpoint

### 9.2 Test Report Template

```markdown
# Test Report

## Environment Information
- RAGFlow backend: http://127.0.0.1:9380
- RAGFlow MCP: http://127.0.0.1:9382
- Supabase: http://localhost:3000
- Agent 1: http://localhost:8008
- Agent 2: http://localhost:8009
- Agent 3: http://localhost:8010

## Test Results
| Test Item | Status | Details |
|--------|------|------|
| Health check | ✓ | All agents respond normally |
| /chat endpoint | ✓ | Fixed path works normally |
| /agent endpoint | ? | To be tested |
| A2A communication | ? | To be tested |
| Memory storage | ? | To be verified |

## Issue Log
1.
2.
```

---

> **After completing the steps above, please tell me the test results.**
