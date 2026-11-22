# RAGFlow Agent Test Guide

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> Based on the correct startup steps in how_to_start.md

---

## 1. Starting RAGFlow (Local Method)

### 1.1 Start the RAGFlow Backend

```bash
cd $RAGFLOW_DIR

# 1. Start the Docker base services
docker compose -f docker/docker-compose-base.yml up -d

# 2. Activate the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# 3. Set PYTHONPATH
export PYTHONPATH=$(pwd)

# 4. Start the backend service (Terminal 1)
python api/ragflow_server.py
```

The backend runs at: **http://127.0.0.1:9380**

### 1.2 Start the RAGFlow MCP Service

```bash
cd $RAGFLOW_DIR

# Make sure you are in the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow
export PYTHONPATH=$(pwd)

# Start the MCP service (Terminal 2)
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key ragflow-mcp-test-token
```

The MCP service runs at: **http://127.0.0.1:9382/mcp/**

---

## 2. Start the LangChain Agent

```bash
cd $REPO_ROOT/extensions/custom_services/langchain_agent

# Make sure you are in the ragflow environment
source $CONDA_PREFIX/bin/activate ragflow

# Set the environment variables
export SUPABASE_URL="https://<YOUR_SUPABASE_PROJECT>.supabase.co"
export SUPABASE_ANON_KEY="Obtained from the Supabase Dashboard"
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS='["YOUR_DATASET_ID"]'
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

# Start the Agent (Terminal 3)
python -m langchain_agent
```

The Agent runs at: **http://127.0.0.1:8008**

---

## 3. Verify the Services Are Running

```bash
# Check the RAGFlow backend
curl http://127.0.0.1:9380/v1/system/version

# Check the MCP service
curl http://127.0.0.1:9382/mcp/

# Check the Agent
curl http://127.0.0.1:8008/health

# List the available MCP tools
curl http://127.0.0.1:8008/ragflow/tools
```

---

## 4. Create a Test Dataset

### Method 1: Via the RAGFlow Web UI

```bash
# Start the frontend (optional, Terminal 4)
cd $RAGFLOW_DIR/knowledge/frontend-vue
pnpm dev
```

Visit: http://localhost:3001

1. Log in / register with RAGFlow
2. Create a knowledge base
3. Copy the knowledge base ID

### Method 2: Via the API

```bash
# Log in
curl -X POST http://127.0.0.1:9380/v1/user/login \
  -H "Content-Type: application/json" \
  -d '{"username": "your_username", "password": "your_password"}'

# Create a knowledge base (requires the token obtained after login)
curl -X POST http://127.0.0.1:9380/v1/kb/create \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Test Dataset",
    "description": "For Agent testing"
  }'
```

---

## 5. Get the Supabase Configuration

Visit: https://supabase.com/dashboard/project/<YOUR_SUPABASE_PROJECT>/settings/api

Copy the following information:
- **project URL**: `https://<YOUR_SUPABASE_PROJECT>.supabase.co`
- **anon/public key**: used for `SUPABASE_ANON_KEY`
- **JWT secret**: used to generate JWT tokens

---

## 6. Natural Language Interaction Test

### 6.1 Generate a JWT Token

```python
import jwt
import datetime

payload = {
    "sub": "test-user-id",
    "role": "authenticated",
    "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30),
}

secret = "YOUR_JWT_SECRET"
token = jwt.encode(payload, secret, algorithm="HS256")
print(token)
```

### 6.2 Chat with the Agent

```bash
export JWT="YOUR_JWT_TOKEN"

# Chat directly in natural language
curl -X POST http://127.0.0.1:8008/agent \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What knowledge bases are there?",
    "session_id": "test_001"
  }'
```

---

## 7. RAGFlow Feature Test Examples

| Feature | Natural Language Command |
|------|-------------|
| List datasets | "What knowledge bases are there?" |
| Create a dataset | "Create a knowledge base called Test" |
| Upload a document | "Upload the file xxx.pdf to the Test knowledge base" |
| Parse a document | "Parse the document I just uploaded" |
| List documents | "What documents are in the Test knowledge base?" |
| Retrieve content | "Search the Test knowledge base for content about AI" |
| List document chunks | "What chunks does the document xxx have?" |
| Create a chat assistant | "Create a chat assistant called Assistant" |

---

## 8. Startup Order Summary

1. **Terminal 1**: RAGFlow Docker base services + backend
2. **Terminal 2**: RAGFlow MCP service
3. **Terminal 3**: LangChain Agent
4. **Optional**: RAGFlow frontend (to operate via the web UI)

---

> Once you have started everything following the steps above, you can chat with the Agent in natural language to test all RAGFlow features!
