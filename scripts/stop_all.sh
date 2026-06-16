#!/bin/bash
# 停止所有服务

echo "停止所有服务..."

# 停止 Agent
pkill -f "langchain_agent" || echo "Agent 未运行"

# 停止 RAGFlow 后端
pkill -f "ragflow_server.py" || echo "RAGFlow 后端未运行"

# 停止 MCP 服务
pkill -f "mcp/server/server.py" || echo "MCP 服务未运行"

# 停止 Docker 服务
cd /home/xiaozhou/Projects/ragflow
docker compose -f docker/docker-compose-base.yml down

echo "所有服务已停止"
