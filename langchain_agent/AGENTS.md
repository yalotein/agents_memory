# LANGCHAIN AGENT SUBTREE

## OVERVIEW
`langchain_agent/` is a standalone FastAPI + LangGraph service (port 8008) layered on top of MCP and Supabase memory.

## WHERE TO LOOK
- API entry: `langchain_agent/api.py`, `langchain_agent/__main__.py`
- Graph orchestration: `langchain_agent/agent_graph.py`, `langchain_agent/enhanced_agent_graph.py`
- Node/tool glue: `langchain_agent/agent_nodes.py`, `langchain_agent/agent_tools.py`
- Persistence/memory: `langchain_agent/supabase_memory.py`, `langchain_agent/checkpointer.py`
- MCP bridge: `langchain_agent/ragflow_mcp.py`
- Tests: `langchain_agent/tests/`

## CONVENTIONS
- Keep `/chat` and `/agent` behavior intentionally distinct.
- Preserve strict request/response typing via `models.py`.
- Use existing settings loader in `config.py`; avoid scattered env access.
- Treat vector cache and migration modules as evolving areas; document behavior changes clearly.

## ANTI-PATTERNS
- Do not commit hardcoded local paths in tests.
- Do not replace structured logging/error handling with broad silent fallbacks.
- Do not assume PostgreSQL checkpointer is fully wired without validating current implementation path.

## COMMANDS
```bash
python -m langchain_agent
pytest langchain_agent/tests/test_checkpointer.py -q
pytest langchain_agent/tests/test_supabase_chat_history.py -q
```
