# PROJECT KNOWLEDGE BASE

**Generated:** 2026-03-27 15:18:16 CST
**Commit:** 8bf029a
**Branch:** main

## OVERVIEW
RAGFlow monorepo variant: Python-first backend (`api/`, `rag/`, `agent/`, `deepdoc/`, `graphrag/`), React/Umi frontend (`web/`), MCP service (`mcp/`), sandbox executor (`sandbox/`), plus local extension services (`langchain_agent/`, `knowledge/frontend-vue/`).

## STRUCTURE
```
ragflow_agent/
├── api/              # Flask API, DB models/services, request validation
├── rag/              # retrieval/chunking/LLM adapters/task executor
├── agent/            # canvas workflow engine, components, tools
├── deepdoc/          # parsers + OCR/layout/vision pipelines
├── graphrag/         # graph extraction/retrieval
├── web/              # React 18 + Umi 4 frontend
├── mcp/              # MCP server/client
├── sandbox/          # gVisor code execution service
├── langchain_agent/  # standalone FastAPI + LangGraph service
├── sdk/python/       # publishable Python SDK
└── docker/           # compose, entrypoint, service templates
```

## WHERE TO LOOK
| Task | Location | Notes |
|---|---|---|
| Add backend endpoint | `api/apps/*.py` + `api/db/services/*.py` | Keep route thin; logic in service layer |
| Change retrieval/chunking | `rag/app/`, `rag/nlp/`, `rag/svr/task_executor.py` | Task executor owns async pipeline |
| Change canvas node/tool | `agent/component/`, `agent/tools/` | Register node/tool in module registries |
| Change frontend page | `web/src/pages/` | Legacy/new page pairs exist; verify target path |
| Change MCP behavior | `mcp/server/server.py` | Legacy SSE + streamable-http coexist |
| Change sandbox execution | `sandbox/executor_manager/` | Linux + Docker + gVisor constraints |
| Change SDK client | `sdk/python/ragflow_sdk/` | Keep dependency surface minimal |

## CONVENTIONS
- Python env: `uv sync --python 3.10` (root), run with `export PYTHONPATH=$(pwd)`.
- Lint/format: pre-commit + ruff (`line-length = 200`, `E402` ignored).
- Tests use priority markers: `p1`, `p2`, `p3`.
- Frontend uses Umi routing + React Query migration; both legacy and `next-*` paths are active.
- API boundary converts key case (frontend camelCase ↔ backend snake_case).

## ANTI-PATTERNS (THIS PROJECT)
- Do not assume one canonical UI path; check legacy/new duplicates before editing.
- Do not add a third HTTP client path in frontend (`request.ts` vs `next-request.ts` already duplicated).
- Do not hardcode local absolute paths in tests/scripts.
- Do not commit test artifacts under `mcp_test/` into new feature diffs.

## COMMANDS
```bash
# Backend dev
uv sync --python 3.10
export PYTHONPATH=$(pwd)
bash docker/launch_backend_service.sh

# Frontend dev
cd web && npm install && npm run dev

# Tests/lint
pre-commit run -a
pytest test/testcases/ --level=p2 --client-type=http
```

## NOTES
- ~~`intergrations/`~~ → `integrations/` (typo fixed in Task 7, 2026-04-02)
- ~~`explaination/`~~ → `docs/develop/api-internals/` (migrated in Task 3, 2026-04-02)
- `langchain_agent/` and `knowledge/frontend-vue/` are local additions and have independent run workflows.

---

## DOCUMENTATION OWNERSHIP POLICY

### Module-level Documentation (AGENTS.md)
Each major module has an `AGENTS.md` file documenting its boundaries and conventions:

| Module | AGENTS.md Location | Owner | Update Triggers |
|--------|-------------------|-------|-----------------|
| api/ | `api/AGENTS.md` | @rebeccaz4 | Route/schema changes, new endpoints |
| rag/ | `rag/AGENTS.md` | @rebeccaz4 | Parser/chunker changes, LLM adapter changes |
| agent/ | `agent/AGENTS.md` | @rebeccaz4 | New components/tools, canvas DSL changes |
| deepdoc/ | `deepdoc/AGENTS.md` | @rebeccaz4 | Parser changes, model updates |
| docker/ | `docker/AGENTS.md` | @rebeccaz4 | Compose changes, port changes |
| sandbox/ | `sandbox/AGENTS.md` | @rebeccaz4 | Security policy changes, executor changes |

### Documentation Types

| Type | Location | Owner | Review Required |
|------|----------|-------|-----------------|
| Architecture plans | `docs/plans/*.md` | @rebeccaz4 | Yes |
| ADRs (Architecture Decisions) | `docs/adr/*.md` | @rebeccaz4 | Yes |
| Runbooks | `docs/runbooks/*.md` | @rebeccaz4 | No |
| Module guides | `docs/modules/*.md` | Module owner | No |
| Dependency reports | `docs/reports/*.md` | @rebeccaz4 | Auto-generated |

### Update Triggers
- **Code changes** → Update affected `AGENTS.md` if boundaries/conventions change
- **New dependencies** → Regenerate `docs/reports/dependency-baseline.md`
- **Architecture changes** → Create or update ADR in `docs/adr/`
- **Ops changes** → Update relevant runbook in `docs/runbooks/`

### Freshness Standards
- AGENTS.md: Update within 1 week of boundary-affecting changes
- Plans: Mark status (Draft/Active/Completed/Deprecated)
- Reports: Regenerate monthly or after major refactors

