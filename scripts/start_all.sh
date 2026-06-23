#!/bin/bash
# 启动 LangChain Agent
#
# 前置条件: 需要先手动启动 RAGFlow 后端和 MCP 服务
#
# 使用方式:
#   bash scripts/start_all.sh

set -e

# 颜色定义
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 项目路径（自动计算 repo 根目录，可用环境变量覆盖）
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAGFLOW_DIR="${RAGFLOW_DIR:-$REPO_ROOT/ragflow}"
AGENT_DIR="${AGENT_DIR:-$REPO_ROOT/extensions/custom_services/langchain_agent}"

# Load local secrets/config if present. Individual defaults below still make the
# script runnable in a minimal checkout, but sourced values take precedence.
if [ -f "$REPO_ROOT/secrets.env" ] && [ -f "$REPO_ROOT/scripts/secrets.sh" ]; then
    # shellcheck disable=SC1091
    source "$REPO_ROOT/scripts/secrets.sh"
fi

# conda/anaconda 激活：默认使用 PATH 上的 conda，可用 CONDA_ACTIVATE 覆盖激活脚本路径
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

# Supabase 配置（本地）
export SUPABASE_URL="${SUPABASE_URL:-http://127.0.0.1:8000}"
export SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY:-YOUR_SUPABASE_ANON_KEY}"

# RAGFlow MCP 配置
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"

# RAGFlow API 配置
export RAGFLOW_API_URL="http://127.0.0.1:9380"

# OpenRouter 配置
export OPENROUTER_API_KEY="YOUR_OPENROUTER_API_KEY"

# RAGFLOW 数据集 ID（需要手动创建后更新）
export RAGFLOW_DATASET_IDS='["test_dataset"]'

# Agent 配置（使用 8009 端口避免与 Patroni 冲突）
export LANGCHAIN_AGENT_PORT=8009

echo -e "${GREEN}======================================"
echo "   启动 LangChain Agent"
echo -e "======================================${NC}"

# 检查服务函数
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

# 显示前置条件
echo -e "\n${BLUE}前置条件检查:${NC}"

# 1. 检查 RAGFlow 后端
echo -n "检查 RAGFlow 后端 (9380)... "
if ! check_service "RAGFlow 后端" "http://127.0.0.1:9380/v1/system/version"; then
    echo -e "\n${RED}错误: RAGFlow 后端未运行${NC}"
    echo ""
    echo "请先启动 RAGFlow 后端:"
    echo -e "${YELLOW}cd $RAGFLOW_DIR${NC}"
    echo -e "${YELLOW}source \"\$CONDA_ACTIVATE\" \"\$CONDA_ENV\"  # 或: conda activate \$CONDA_ENV${NC}"
    echo -e "${YELLOW}export PYTHONPATH=\$(pwd)${NC}"
    echo -e "${YELLOW}bash docker/launch_backend_service.sh${NC}"
    echo ""
    exit 1
fi

# 2. 检查 MCP 服务
echo -n "检查 MCP 服务 (9382)... "
if ! check_service "MCP 服务" "http://127.0.0.1:9382/mcp/"; then
    echo -e "\n${RED}错误: MCP 服务未运行${NC}"
    echo ""
    echo "请先启动 MCP 服务:"
    echo -e "${YELLOW}cd $RAGFLOW_DIR${NC}"
    echo -e "${YELLOW}python -u mcp/server/server.py \\${NC}"
    echo -e "${YELLOW}  --base-url http://127.0.0.1:9380 \\${NC}"
    echo -e "${YELLOW}  --host 127.0.0.1 \\${NC}"
    echo -e "${YELLOW}  --port 9382 \\${NC}"
    echo -e "${YELLOW}  --mode self-host \\${NC}"
    echo -e "${YELLOW}  --api-key ragflow-mcp-test-token${NC}"
    echo ""
    exit 1
fi

echo -e "\n${GREEN}前置条件满足，开始启动 Agent...${NC}\n"

# 3. 激活环境并启动 Agent
cd "$AGENT_DIR"

# 激活 ragflow 环境
activate_conda_env
# 添加 RAGFlow 和 langchain_agent 到 PYTHONPATH
export PYTHONPATH="$RAGFLOW_DIR:$REPO_ROOT/extensions/custom_services"

# 检查是否已安装依赖
if ! python -c "import fastapi" 2>/dev/null; then
    echo -e "${YELLOW}安装 Agent 依赖...${NC}"
    pip install -e . -q
fi

# 启动 Agent（检查真正的 Agent 响应 {"ok": true}）
if curl -s http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}/health 2>/dev/null | grep -q '"ok": true'; then
    echo -e "${YELLOW}Agent 已在运行${NC}"
else
    echo -e "${GREEN}启动 LangChain Agent...${NC}"
    # 后台启动 Agent
    nohup python -m langchain_agent > /tmp/agent.log 2>&1 &
    AGENT_PID=$!
    echo "Agent PID: $AGENT_PID"
    sleep 3
fi

echo ""
echo -e "${BLUE}======================================"
echo -e "   服务状态"
echo -e "======================================${NC}"

check_service "RAGFlow 后端 (9380)" "http://127.0.0.1:9380/v1/system/version"
check_service "MCP 服务 (9382)" "http://127.0.0.1:9382/mcp/"
check_service "Agent (${LANGCHAIN_AGENT_PORT:-8009})" "http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}/health"

echo ""
echo -e "${GREEN}======================================"
echo -e "   下一步操作"
echo -e "======================================${NC}"
echo ""
echo -e "${YELLOW}与 Agent 对话:${NC}"
echo "   export AGENT_URL=\"http://127.0.0.1:${LANGCHAIN_AGENT_PORT:-8009}\""
echo "   cd $REPO_ROOT"
echo "   python scripts/chat_with_agent.py"
echo ""
