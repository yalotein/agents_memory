# Real-Environment Testing Guide (Based on Actual Code)

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> Updated: 2024-12-20
> Based on analysis of the actual code structure

---

## 1. Startup Steps

### 1.1 Start the RAGFlow Base Services

```bash
# Go to the RAGFlow directory
cd $RAGFLOW_DIR

# Start the base services
docker compose -f docker/docker-compose-base.yml up -d

# Check status
docker compose -f docker/docker-compose-base.yml ps
```

### 1.2 Start the RAGFlow Backend

```bash
# Activate the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# Set PYTHONPATH
export PYTHONPATH=$RAGFLOW_DIR

# Start the backend (terminal 1)
python api/ragflow_server.py
```

The backend will run at http://127.0.0.1:9380

### 1.3 Start the MCP Server

```bash
# In the RAGFlow directory
cd $RAGFLOW_DIR
source $CONDA_PREFIX/bin/activate ragflow
export PYTHONPATH=$RAGFLOW_DIR

# Start the MCP server (terminal 2)
python mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

The MCP server will run at http://127.0.0.1:9382/mcp/

---

## 2. Start the LangChain Agent

### 2.1 Start a Single Agent

```bash
# Go to the LangChain Agent directory
cd $REPO_ROOT/extensions/custom_services/langchain_agent

# Activate the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# Set environment variables
export SUPABASE_URL="http://127.0.0.1:8000"
export SUPABASE_ANON_KEY="your_anon_key"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["dataset_id_1"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

# Start the agent
python -m langchain_agent
```

The agent will run at http://127.0.0.1:8008

### 2.2 Start Multiple Agents (for A2A Testing)

Multiple terminal windows are needed:

```bash
# Agent 1 (terminal 1) - port 8008
export LANGCHAIN_AGENT_PORT=8008
export A2A_AGENT_ID=ragflow_agent_1
# ... other environment variables as above
python -m langchain_agent

# Agent 2 (terminal 2) - port 8009
export LANGCHAIN_AGENT_PORT=8009
export A2A_AGENT_ID=ragflow_agent_2
# ... other environment variables as above
python -m langchain_agent

# Agent 3 (terminal 3) - port 8010
export LANGCHAIN_AGENT_PORT=8010
export A2A_AGENT_ID=ragflow_agent_3
# ... other environment variables as above
python -m langchain_agent
```

---

## 3. Manual Test Commands

### 3.1 Health Checks

```bash
# Check agent 1
curl http://127.0.0.1:8008/health

# Check agent 2
curl http://127.0.0.1:8009/health

# Check agent 3
curl http://127.0.0.1:8010/health
```

### 3.2 List Available MCP Tools

```bash
curl http://127.0.0.1:8008/ragflow/tools
```

### 3.3 Call a RAGFlow Tool Directly

```bash
curl -X POST http://127.0.0.1:8008/ragflow/call \
  -H "Content-Type: application/json" \
  -d '{
    "name": "ragflow_sessions_ask",
    "arguments": {
      "question": "What is a multi-agent system?"
    }
  }'
```

---

## 4. About the JWT Token

### Problem: /chat and /agent Require a JWT

These two endpoints require a Supabase JWT token for authentication. There are two ways to obtain one:

### Option 1: Use Supabase Auth (Recommended)

If the Supabase Auth service is running:

```bash
# Register a user
curl -X POST http://127.0.0.1:9999/auth/v1/signup \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "password123"
  }'

# Log in to get a token
curl -X POST http://127.0.0.1:9999/auth/v1/token?grant_type=password \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "password123"
  }'
```

Copy the `access_token` from the response.

### Option 2: Manually Generate a Test Token (Testing Only)

```python
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
}

# Use your JWT_SECRET
secret = "your-jwt-secret"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
```

### Using the JWT

```bash
export JWT="your-jwt-token"

# Test /chat
curl -X POST http://127.0.0.1:8008/chat \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Hello",
    "session_id": "test_001"
  }'
```

---

## 5. Interactive Testing

### 5.1 Using a Browser

If the agent frontend has been started, you can visit:
- RAGFlow frontend: http://localhost:3001
- Or hosted at: http://127.0.0.1:9380/

### 5.2 Using a Python Interactive Script

Create a simple Python script:

```python
import requests

BASE_URL = "http://127.0.0.1:8008"
JWT = "your-jwt-token"

# Call a RAGFlow tool directly (no JWT needed)
response = requests.post(
    f"{BASE_URL}/ragflow/call",
    json={
        "name": "ragflow_sessions_ask",
        "arguments": {"question": "What is a multi-agent?"}
    }
)
print(response.json())

# Call /chat (JWT required)
response = requests.post(
    f"{BASE_URL}/chat",
    headers={"Authorization": f"Bearer {JWT}"},
    json={
        "message": "Hello",
        "session_id": "test_001"
    }
)
print(response.json())
```

---

## 6. Currently Known Issues

### 6.1 Environment Variables That Need to Be Resolved

| Environment Variable | Current Value | Description |
|----------|--------|------|
| SUPABASE_URL | ? | Supabase REST API address |
| SUPABASE_ANON_KEY | ? | Supabase anonymous access key |
| RAGFLOW_DATASET_IDS | ? | RAGFlow dataset IDs |

### 6.2 How to Obtain These Values?

**RAGFLOW_DATASET_IDS**:
```bash
# After logging into RAGFlow, get them via the API
curl http://127.0.0.1:9380/v1/kb/list
```

**SUPABASE_URL and ANON_KEY**:
- You need to start the Supabase service first
- Or use an existing Supabase project

---

## 7. Summary

### Tests You Can Run Now

1. **Tests that do not require a JWT**:
   - Health check: `curl http://127.0.0.1:8008/health`
   - List tools: `curl http://127.0.0.1:8008/ragflow/tools`
   - Call a tool directly: `curl -X POST http://127.0.0.1:8008/ragflow/call ...`

2. **Tests that require a JWT**:
   - The /chat endpoint
   - The /agent endpoint

### Next Steps

Please tell me:
1. Do you already have a Supabase configuration?
2. Which features do you want to test first?
3. Do you need help setting up Supabase?
