## ragflow/langchain_agent

This directory provides a standalone FastAPI service for:
- Saving conversation history (Q/A records) for each user through **Supabase (RLS + JWT)**
- Calling **all tools** from RAGFlow through **MCP** to complete retrieval augmentation and knowledge base operations (True Agent: LLM automatically selects which tools to call in the agent loop)

### Prerequisites

- Already started according to `ragflow/how_to_start.md`:
  - RAGFlow backend: `http://127.0.0.1:9380`
  - RAGFlow MCP server (streamable-http): `http://127.0.0.1:9382/mcp/`
- Runtime environment: **conda `ragflow` environment**

### Environment Variables (Minimum)

- `SUPABASE_URL`: in the form `http://<server>:8000` (self-hosted) or `https://<project>.supabase.co`
- `SUPABASE_ANON_KEY`: anon key (triggers RLS with user JWT)
- `RAGFLOW_MCP_URL`: default `http://127.0.0.1:9382/mcp/`
- `RAGFLOW_DATASET_IDS`: default dataset ID list (JSON array or comma-separated)
- `OPENROUTER_API_KEY`: OpenRouter key (True Agent's LLM)
- `OPENROUTER_BASE_URL`: default `https://openrouter.ai/api/v1`
- `OPENROUTER_MODEL`: default `qwen/qwen3-30b-a3b-thinking-2507`
- `LANGCHAIN_AGENT_MODE`: default `tool_calling` (optional `react` fallback)
- `LANGCHAIN_AGENT_ALLOW_DESTRUCTIVE_TOOLS`: default `false` (true to allow delete/rm type tools)

### Supabase Table Creation / Enable RLS

Execute in Supabase Studio/SQL Editor:
- `ragflow/langchain_agent/supabase_schema.sql`

### Start (Development)

In the `ragflow/` directory:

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

Default listening on `http://127.0.0.1:8008`.

### API (Summary)

- `GET /health`
- `POST /agent`: True Agent (LLM automatically selects MCP tools to call)
- `POST /chat`: Fixed chain (compatible/simplified)
- `GET /ragflow/tools`: List MCP tools
- `POST /ragflow/call`: Passthrough call to any MCP tool (debugging/verification)
