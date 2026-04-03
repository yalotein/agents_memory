# Extensions / Secondary Development

This directory serves as the canonical reference for all project-specific secondary-development code that extends or integrates with upstream RAGFlow.

## Custom Modules

| Directory | Description |
|-----------|-------------|
| [`langchain_agent/`](../langchain_agent/) | LangChain + LangGraph agent with Supabase memory, RAGFlow MCP integration, and multi-agent orchestration |
| [`knowledge/`](../knowledge/) | Custom knowledge frontend (Vue 3 + Vite) |
| [`agentic_reasoning/`](../agentic_reasoning/) | Deep-research and agentic reasoning utilities |
| [`common/`](../common/) | Shared utility helpers (float, string, time) |
| [`core/`](../core/) | Core enumerations and base types |
| [`plugin/`](../plugin/) | Plugin manager and embedded plugins |
| [`chat_demo/`](../chat_demo/) | Standalone HTML chat widget demos |
| [`admin/`](../admin/) | Admin client and server tooling |
| [`supabase-project/`](../supabase-project/) | Supabase self-hosted project configuration |
| [`mcp_test/`](../mcp_test/) | MCP integration test artifacts |
| [`integrations/`](../integrations/) | Third-party integrations (Chrome extension, WeChat, Firecrawl, etc.) |
| [`infra/`](../infra/) | Infrastructure helpers (hashing, IDs, timing, path utilities) |
| [`test/`](../test/) | Custom test suites |

## Scripts

Utility scripts are located in [`scripts/`](../scripts/). This includes:

- `configure_timeout.sh` – configure RAGFlow LLM timeout settings
- `restart_ragflow.sh` – restart RAGFlow backend services
- `run_mvp_test.sh` – run the LangChain agent MVP test suite
- `show_env.sh` – display current environment/distribution info
- `debug_agent.py` – debug LangChain agent execution
- `debug_agent_detailed.py` – detailed debug version

## Upstream RAGFlow

The upstream RAGFlow codebase lives directly at the repository root alongside these extensions. Core upstream directories include: `agent/`, `api/`, `rag/`, `deepdoc/`, `graphrag/`, `web/`, `docker/`, `mcp/`, `sandbox/`, `sdk/`, `conf/`, `helm/`.

> **Note:** Avoid modifying upstream directories directly. Prefer adding adapters or wrappers in the extensions listed above.
