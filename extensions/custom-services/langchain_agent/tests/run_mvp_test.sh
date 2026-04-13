#!/bin/bash
# MVP 测试环境配置脚本

# 激活 ragflow conda 环境
echo "🔄 激活 ragflow conda 环境..."
eval "$(conda shell.bash hook)"
conda activate ragflow

# 设置环境变量
echo "📝 配置环境变量..."

# Supabase 配置
export SUPABASE_URL="https://onmsolyfvldzgortcvup.supabase.co"
export SUPABASE_ANON_KEY="sb_publishable_ndYGJtXrYvMRvlUIhm6RrA_X_yGSXXn"

# RAGFlow MCP 配置
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"

# 注意：需要根据实际情况设置你的 dataset IDs
# 如果不确定，可以先查询 RAGFlow 的数据集列表
export RAGFLOW_DATASET_IDS=""

# OpenRouter 配置（用于 LLM）
export OPENROUTER_API_KEY=""
export OPENROUTER_BASE_URL="https://openrouter.ai/api/v1"
export OPENROUTER_MODEL="qwen/qwen3-30b-a3b-thinking-2507"

# Agent 配置
export LANGCHAIN_AGENT_MODE="tool_calling"
export LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS="false"

# 服务配置
export LANGCHAIN_AGENT_HOST="127.0.0.1"
export LANGCHAIN_AGENT_PORT="8008"

# 检查必需的环境变量
echo ""
echo "🔍 检查环境变量..."

if [ -z "$RAGFLOW_DATASET_IDS" ]; then
    echo "⚠️  警告: RAGFLOW_DATASET_IDS 未设置"
    echo ""
    echo "请先运行以下命令获取数据集 ID:"
    echo "  curl http://127.0.0.1:9382/mcp/tools/list"
    echo ""
    echo "然后设置:"
    echo "  export RAGFLOW_DATASET_IDS=\"dataset_id_1,dataset_id_2\""
    echo ""
    read -p "按 Enter 继续或 Ctrl+C 退出..."
fi

if [ -z "$OPENROUTER_API_KEY" ]; then
    echo "⚠️  警告: OPENROUTER_API_KEY 未设置"
    echo ""
    echo "请设置你的 OpenRouter API Key:"
    echo "  export OPENROUTER_API_KEY=\"sk-or-...\""
    echo ""
    read -p "按 Enter 继续或 Ctrl+C 退出..."
fi

echo ""
echo "✅ 环境配置完成！"
echo ""
echo "环境变量摘要:"
echo "  SUPABASE_URL: $SUPABASE_URL"
echo "  RAGFLOW_MCP_URL: $RAGFLOW_MCP_URL"
echo "  RAGFLOW_DATASET_IDS: ${RAGFLOW_DATASET_IDS:-未设置}"
echo "  OPENROUTER_API_KEY: ${OPENROUTER_API_KEY:+已设置}"
echo ""

# 运行测试
echo "🚀 开始运行 MVP 测试..."
echo ""

cd /home/xiaozhou/Projects/ragflow_agent
python -m langchain_agent.tests.test_mvp
