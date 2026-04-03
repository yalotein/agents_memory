#!/bin/bash
# MVP 测试脚本

# 激活 ragflow conda 环境
source ~/Softwares/anaconda3/etc/profile.d/conda.sh
conda activate ragflow

# 设置环境变量 - 从环境变量或 .env 文件读取
# SECURITY: 硬编码密钥已移除，请设置以下环境变量：
#   export SUPABASE_URL="your-supabase-url"
#   export SUPABASE_ANON_KEY="your-supabase-anon-key"
#   export RAGFLOW_DATASET_IDS="your-dataset-id"
#   export OPENROUTER_API_KEY="your-openrouter-key"

: "${SUPABASE_URL:?"Error: SUPABASE_URL is not set. Please export SUPABASE_URL."}"
: "${SUPABASE_ANON_KEY:?"Error: SUPABASE_ANON_KEY is not set. Please export SUPABASE_ANON_KEY."}"
: "${RAGFLOW_DATASET_IDS:?"Error: RAGFLOW_DATASET_IDS is not set. Please export RAGFLOW_DATASET_IDS."}"
: "${OPENROUTER_API_KEY:?"Error: OPENROUTER_API_KEY is not set. Please export OPENROUTER_API_KEY."}"

export RAGFLOW_MCP_URL="${RAGFLOW_MCP_URL:-http://127.0.0.1:9382/mcp/}"
export OPENROUTER_BASE_URL="https://openrouter.ai/api/v1"
export OPENROUTER_MODEL="qwen/qwen3-30b-a3b-thinking-2507"
export LANGCHAIN_AGENT_MODE="tool_calling"

# 进入项目根目录（scripts/ 的上一级）
cd "$(cd "$(dirname "$0")/.." && pwd)"

# 运行测试
echo "======================================"
echo "开始运行 MVP 测试"
echo "======================================"
python langchain_agent/tests/test_mvp.py 2>&1 | tee mvp_test_output.log

echo "======================================"
echo "测试完成"
echo "======================================"
