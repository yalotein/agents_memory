#!/bin/bash
# 停止所有服务

# 自动计算 repo 根目录，可用 RAGFLOW_DIR 环境变量覆盖
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAGFLOW_DIR="${RAGFLOW_DIR:-$REPO_ROOT/ragflow}"

echo "停止所有服务..."

# 停止 Agent
pkill -f "langchain_agent" || echo "Agent 未运行"

# 停止 RAGFlow 后端
pkill -f "ragflow_server.py" || echo "RAGFlow 后端未运行"

# 停止 MCP 服务
pkill -f "mcp/server/server.py" || echo "MCP 服务未运行"

# 停止 Docker 服务
cd "$RAGFLOW_DIR"
docker compose -f docker/docker-compose-base.yml down

echo "所有服务已停止"
