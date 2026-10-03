#!/bin/bash
# Start the LangChain Agent (memory slice).
#
# The RAGFlow backend/MCP services are optional: start them only when
# retrieval/RAG capability is needed; the agent's memory slice runs without
# them.
#
# Usage:
#   bash scripts/start_all.sh

set -e

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Project paths (repo root derived automatically; override via env vars)
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)"
if [ -z "$REPO_ROOT" ]; then
    REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
RAGFLOW_DIR="${RAGFLOW_DIR:-$REPO_ROOT/ragflow}"
AGENT_DIR="${AGENT_DIR:-$REPO_ROOT/extensions/custom_services/langchain_agent}"

# Load local secrets/config if present. Individual defaults below still make the
# script runnable in a minimal checkout, but sourced values take precedence.
if [ -f "$REPO_ROOT/secrets.env" ] && [ -f "$REPO_ROOT/scripts/secrets.sh" ]; then
    # shellcheck disable=SC1091
    source "$REPO_ROOT/scripts/secrets.sh"
fi

# conda/anaconda activation: conda from PATH by default; override the
# activation script path via CONDA_ACTIVATE
CONDA_ACTIVATE="${CONDA_ACTIVATE:-$(command -v activate 2>/dev/null || echo conda)}"
CONDA_ENV="${CONDA_ENV:-ragflow}"
activate_conda_env() {
    if [ "$CONDA_ACTIVATE" = "conda" ]; then
        conda activate "$CONDA_ENV"
    else
        # shellcheck disable=SC1090
        source "$CONDA_ACTIVATE" "$CONDA_ENV"
    fi
}

# Supabase config (local)
export SUPABASE_URL="${SUPABASE_URL:-http://127.0.0.1:8000}"
export SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY:-YOUR_SUPABASE_ANON_KEY}"

# RAGFlow MCP config
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"

# RAGFlow API config
export RAGFLOW_API_URL="http://127.0.0.1:9380"

# OpenRouter config (does not override a key already provided via env/secrets.env)
export OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-YOUR_OPENROUTER_API_KEY}"

# RAGFlow dataset IDs (create them manually, then update)
export RAGFLOW_DATASET_IDS='["test_dataset"]'

# Agent config (port 8009 avoids the Patroni conflict)
# LANGCHAIN_AGENT_PORT is this script's historic variable; the app itself reads
# AGENT_PORT (see __main__.py)
export LANGCHAIN_AGENT_PORT="${LANGCHAIN_AGENT_PORT:-8009}"
export AGENT_PORT="${AGENT_PORT:-$LANGCHAIN_AGENT_PORT}"

# PID file location (stop_all.sh relies on it to stop only this script's processes)
AGENT_PID_FILE="${AGENT_PID_FILE:-/tmp/agents_memory_agent.pid}"

echo -e "${GREEN}======================================"
echo "   Starting LangChain Agent"
echo -e "======================================${NC}"

# Service check helper
check_service() {
    local name=$1
    local url=$2
    if curl -s "$url" > /dev/null 2>&1; then
        echo -e "${GREEN}✓${NC} $name"
        return 0
    else
        echo -e "${RED}✗${NC} $name"
        return 1
    fi
}

# Preconditions
echo -e "\n${BLUE}Precondition checks:${NC}"

# 1. RAGFlow backend (optional: only the retrieval path needs it; the memory
#    slice starts without it)
echo -n "Checking RAGFlow backend (9380)... "
if ! check_service "RAGFlow backend" "http://127.0.0.1:9380/v1/system/version"; then
    echo -e "${YELLOW}Warning: RAGFlow backend not running — retrieval/RAG unavailable, but the agent's memory slice can still start.${NC}"
    echo -e "${YELLOW}For RAGFlow: cd $RAGFLOW_DIR && bash docker/launch_backend_service.sh${NC}"
fi

# 2. MCP service (optional: same as above)
echo -n "Checking MCP service (9382)... "
if ! check_service "MCP service" "http://127.0.0.1:9382/mcp/"; then
    echo -e "${YELLOW}Warning: RAGFlow MCP service not running — RAGFlow tool calls unavailable, but the agent's memory slice can still start.${NC}"
    echo -e "${YELLOW}For MCP: cd $RAGFLOW_DIR && python -u mcp/server/server.py --base-url http://127.0.0.1:9380 --host 127.0.0.1 --port 9382 --mode self-host --api-key ragflow-mcp-test-token${NC}"
fi

echo -e "\n${GREEN}Starting agent (memory slice; missing RAGFlow components only degrade retrieval)...${NC}\n"

# 3. Activate the environment and start the agent (run from the repo root;
#    pyproject.toml lives there)
cd "$REPO_ROOT"

# Activate the ragflow environment
activate_conda_env
# Add RAGFlow and the repo root to PYTHONPATH (the latter enables python -m
# extensions.* launches)
export PYTHONPATH="$RAGFLOW_DIR:$REPO_ROOT"

# Check whether dependencies are installed (editable install covers extensions.*)
if ! python -c "import fastapi" 2>/dev/null; then
    echo -e "${YELLOW}Installing agent dependencies...${NC}"
    pip install -e "$REPO_ROOT" -q
fi

AGENT_HEALTH_URL="http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}/health"

# Start the agent (/health returns {"status": "ok", ...}; see app.py)
if curl -s "$AGENT_HEALTH_URL" 2>/dev/null | grep -q '"status": *"ok"'; then
    echo -e "${YELLOW}Agent already running${NC}"
else
    echo -e "${GREEN}Starting LangChain Agent...${NC}"
    # Start the agent in the background (canonical module path)
    nohup python -m extensions.custom_services.langchain_agent > /tmp/agent.log 2>&1 &
    AGENT_PID=$!
    echo "Agent PID: $AGENT_PID"
    echo "$AGENT_PID" > "$AGENT_PID_FILE"
    sleep 3

    # Verify the process survived and /health answers before printing green status
    if ! kill -0 "$AGENT_PID" 2>/dev/null; then
        echo -e "${RED}Error: agent process exited immediately (PID $AGENT_PID)${NC}"
        echo -e "${RED}Recent log (/tmp/agent.log):${NC}"
        tail -n 20 /tmp/agent.log 2>/dev/null || true
        exit 1
    fi
    if ! curl -s "$AGENT_HEALTH_URL" 2>/dev/null | grep -q '"status": *"ok"'; then
        echo -e "${RED}Error: agent process alive but /health did not return {\"status\": \"ok\"}${NC}"
        echo -e "${RED}Recent log (/tmp/agent.log):${NC}"
        tail -n 20 /tmp/agent.log 2>/dev/null || true
        exit 1
    fi
fi

echo ""
echo -e "${BLUE}======================================"
echo -e "   Service status"
echo -e "======================================${NC}"

check_service "RAGFlow backend (9380)" "http://127.0.0.1:9380/v1/system/version" || true
check_service "MCP service (9382)" "http://127.0.0.1:9382/mcp/" || true
check_service "Agent (${LANGCHAIN_AGENT_PORT:-8009})" "http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}/health" || true

echo ""
echo -e "${GREEN}======================================"
echo -e "   Next steps"
echo -e "======================================${NC}"
echo ""
echo -e "${YELLOW}Chat with the agent:${NC}"
echo "   export AGENT_URL=\"http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}\""
echo "   cd $REPO_ROOT"
echo "   python scripts/chat_with_agent.py"
echo ""
