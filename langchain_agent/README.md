## ragflow/langchain_agent

这个目录提供一个独立的 FastAPI 服务，用于：
- 通过 **Supabase（RLS + JWT）** 保存每个用户的对话记忆（Q/A 记录）
- 通过 **MCP** 调用 RAGFlow 的 **全部 tools** 完成检索增强与知识库运维（真 Agent：LLM 在 agent loop 中自动选择调用哪些 tools）

### 前置条件

- 已按 `ragflow/how_to_start.md` 启动：
  - RAGFlow backend: `http://127.0.0.1:9380`
  - RAGFlow MCP server (streamable-http): `http://127.0.0.1:9382/mcp/`
- 运行环境：**conda `ragflow` 环境**

### 环境变量（最小）

- `SUPABASE_URL`：形如 `http://<server>:8000`（自托管）或 `https://<project>.supabase.co`
- `SUPABASE_ANON_KEY`：anon key（配合用户 JWT 触发 RLS）
- `RAGFLOW_MCP_URL`：默认 `http://127.0.0.1:9382/mcp/`
- `RAGFLOW_DATASET_IDS`：默认数据集 ID 列表（JSON 数组或逗号分隔）
- `OPENROUTER_API_KEY`：OpenRouter key（真 Agent 的 LLM）
- `OPENROUTER_BASE_URL`：默认 `https://openrouter.ai/api/v1`
- `OPENROUTER_MODEL`：默认 `qwen/qwen3-30b-a3b-thinking-2507`
- `LANGCHAIN_AGENT_MODE`：默认 `tool_calling`（可选 `react` 兜底）
- `LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS`：默认 `false`（true 才允许 delete/rm 类工具）

### Supabase 建表 / 开 RLS

在 Supabase Studio/SQL Editor 执行：
- `ragflow/langchain_agent/supabase_schema.sql`

### 启动（开发）

在 `ragflow/` 目录下：

```bash
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow
cd /home/xiaozhou/Projects/ragflow
export PYTHONPATH=$(pwd)

export SUPABASE_URL="http://127.0.0.1:8000"
export SUPABASE_ANON_KEY="..."
export RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/"
export RAGFLOW_DATASET_IDS="id1,id2"
export OPENROUTER_API_KEY="sk-or-..."

python -m langchain_agent
```

默认监听 `http://127.0.0.1:8008`。

### API（摘要）

- `GET /health`
- `POST /agent`：真 Agent（LLM 自动选择调用 MCP tools）
- `POST /chat`：固定链路（兼容/简化）
- `GET /ragflow/tools`：列出 MCP tools
- `POST /ragflow/call`：透传调用任意 MCP tool（调试/验证）

