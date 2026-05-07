#!/bin/bash
# agents_memory LangChain Agent 启动脚本

cd /home/xiaozhou/Projects/ragflow
export PYTHONPATH=/home/xiaozhou/Projects/ragflow:/home/xiaozhou/Projects/agents_memory

# 加载 Agent 环境变量
export $(grep -v '^#' /home/xiaozhou/Projects/agents_memory/extensions/custom-services/langchain_agent/.env | xargs)

# 启动 Agent
echo Starting LangChain Agent on http://0.0.0.0:9000...
python -m langchain_agent
