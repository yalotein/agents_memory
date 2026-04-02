# Module Documentation

This section contains documentation for each major module in the RAGFlow Agent project.

## Module Index

| Module | AGENTS.md Location | Description |
|--------|-------------------|-------------|
| **api/** | [`api/AGENTS.md`](../../api/AGENTS.md) | Flask API, DB models/services, request validation |
| **rag/** | [`rag/AGENTS.md`](../../rag/AGENTS.md) | Chunking, retrieval, LLM adapters, task executor |
| **agent/** | [`agent/AGENTS.md`](../../agent/AGENTS.md) | Canvas workflow engine, components, tools |
| **deepdoc/** | [`deepdoc/AGENTS.md`](../../deepdoc/AGENTS.md) | Document parsing, OCR, layout/vision pipelines |
| **graphrag/** | - | Graph extraction/retrieval |
| **sandbox/** | [`sandbox/AGENTS.md`](../../sandbox/AGENTS.md) | Code execution service with gVisor |
| **docker/** | [`docker/AGENTS.md`](../../docker/AGENTS.md) | Deployment and local orchestration |
| **langchain_agent/** | - | Standalone FastAPI + LangGraph service |
| **mcp/** | - | MCP server/client |

## How to Read These Docs

1. **New to the project?** Start with the main [`AGENTS.md`](../../AGENTS.md) for project overview
2. **Working on a specific module?** Go to that module's AGENTS.md (linked above)
3. **Need API details?** See [`api/AGENTS.md`](../../api/AGENTS.md) WHERE TO LOOK section
4. **Troubleshooting?** See [`operations/README.md`](../operations/README.md)

## Contributing

When updating module documentation:
1. Keep the module's `AGENTS.md` in sync with code changes
2. Update the "WHERE TO LOOK" section if file locations change
3. Add "ANTI-PATTERNS" for common mistakes to avoid
4. Include example commands in the "COMMANDS" section

---

**Owner:** @rebeccaz4
**Last Updated:** 2026-04-02
