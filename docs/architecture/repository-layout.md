# Repository Layout, Branches & Runtime Topology

## Top-level map

```
agents_memory/
├── ragflow/                  🔌 vendored RAGFlow engine (~78 MB) — the capability layer
│   ├── api/                  Flask /v1 API server (ragflow_server.py, :9380) + blueprints
│   ├── mcp/server/server.py  MCP server (:9382) — 49 tools (25 ragflow_* + 24 ragflow_web_*)
│   ├── agent/                RAGFlow's OWN canvas/agent engine (separate from our orchestrator)
│   ├── deepdoc/              document parsing/vision (pdf, docx, xlsx, html, OCR …)
│   ├── web/                  React + UmiJS frontend (the one actually present)
│   ├── conf/service_conf.yaml  ports + infra hosts (mysql/redis/es/minio)
│   ├── memory.md             ★ authoritative memory design
│   ├── todo.md               ★ MCP × skills × orchestrator roadmap (Phases 0–4)
│   ├── RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md  ★ agent optimization design (Phases 1–3)
│   ├── how_to_start.md       run guide (⚠ machine-specific /home/xiaozhou paths)
│   └── {LEGACY_NEXT,MIGRATION_VUE,TIMEOUT_CONFIG_CHANGES}.md  local-mod notes (some stale)
│
├── extensions/               ✅ the custom code that makes this "agents_memory", not plain RAGFlow
│   ├── a2a/skills.py         A2A SkillRegistry (only file here; server/registry/client absent)
│   ├── claude-code-skills/auto_commit.py   git automation helper (the whole "skills" layer, today)
│   ├── custom_services/langchain_agent/    production hardening: cache, rate-limit, tracing, errors (importable pkg)
│   └── testing/
│       ├── demo_agent/       ★ reference A2A agent (FastAPI) used by the test env
│       └── test_{a2a_integration,vector_benchmark}.py
│
├── supabase-project/         🔌 vendored self-hosted Supabase stack (13 services) — the backing store
│   ├── docker-compose.yml    all services, images, ports
│   ├── volumes/{api/kong.yml, db/*.sql, functions/…}   gateway routes + DB init
│   └── {dev,docker-compose.s3.yml,reset.sh,utils/}     dev overlay, S3 overlay, key/passwd tools
│
├── scripts/                  ✅ ops & provisioning: start_all/stop_all, init-db.sql,
│                                setup_provisioning.py, supabase_login.py, chat/interactive clients
├── tests/test_real_a2a.py    ✅ network-level A2A test driver (hits the live compose env)
├── config/test_agents.yaml   ✅ A2A agent registry + ACL for the test env
├── docker-compose.test.yml   ✅ the 3-agent A2A test environment
├── .env.a2a                  ✅ current-agent A2A identity (ragflow_agent)
├── docs/                     ✅ architecture/ (this) + plans/ (dated plans, see docs/plans/README.md)
├── pyproject.toml            ✅ PEP 621 packaging + ruff + pytest config (P1; `pip install -e .[dev]`)
├── .gitignore  LICENSE (MPL-2.0)
```

**Rule of thumb:** `ragflow/` and `supabase-project/` are **vendored** — treat them as upstream and
keep local changes minimal and documented. The project's own identity lives in `extensions/`,
`scripts/`, `tests/`, `config/`, and the design docs under `ragflow/*.md`.

## Branch landscape

`main` is an **empty initial commit** (just `.gitignore` + `LICENSE`). All real content lives on
feature branches. These docs describe **`new-update`**.

| Branch | Tip | Notes |
|--------|-----|-------|
| `main` | `Initial commit` | Empty scaffold. |
| **`new-update`** | `feat: add RAGFlow integration` | **Documented here.** Vendored RAGFlow + extensions + supabase + tests. |
| `copilot/reorganize-repository-structure` | `Add teammate-oriented README guide…` | Most-evolved structure; includes a root reorg + dev changelog vs RAGFlow v0.21.1. |
| `feature/a2a-integration` | `feat: add A2A …` | On top of `Initial commit: agents_memory v0.1.0`. |
| `feature/english-translation-and-project-structure` | same tip as a2a-integration | Translation/structure work. |
| `sync-ragflow-agent-content` | `Sync with ragflow_agent …` | RAGFlow agent content sync. |

If you start integration work, first decide which branch is the integration target — they have not
been merged.

## Tooling & runtimes

A root **`pyproject.toml`** is now committed (P1): PEP 621 metadata for the `agents-memory`
distribution (0.1.0, `requires-python>=3.11`), setuptools `packages.find` with `include = ["extensions*"]`,
plus `[tool.ruff]` and `[tool.pytest.ini_options]`. The dev setup is `pip install -e .[dev]` (pulls
ruff, pytest, pytest-asyncio, httpx, pyyaml, uvicorn, redis); core runtime deps are just
`fastapi` + `pydantic`. No lockfile is committed yet. The remaining toolchain, gathered from the docs
and scripts:

- **Python**: the vendored RAGFlow + agent docs assume a **conda env named `ragflow`**
  (`how_to_start.md`); the timeout doc references a `.venv` (inconsistent). The demo agent targets
  **Python 3.11** (`Dockerfile`). Qdrant cache needs **3.11+** (qdrant-client 1.17 breaks on 3.10).
- **Node**: RAGFlow frontend uses **pnpm** (React/UmiJS in `web/`; docs describe a Vue/Vite app that
  is not in this checkout).
- **Containers**: **Docker Compose** drives Supabase (`supabase-project/`), the RAGFlow base infra
  (`ragflow/docker/docker-compose-base.yml`), and the A2A test env (`docker-compose.test.yml`).
- **LLM gateway**: **OpenRouter** (`OPENROUTER_*`), default model `anthropic/claude-sonnet-4-5`.

The build system is **setuptools** (`build-backend = "setuptools.build_meta"`). Keep `CLAUDE.md`
commands and this section in sync when dependencies or tool config change.

## Runtime topology & ports (authoritative reference)

Distinct process groups. **Note the host-port collision on `8000`**: Kong (Supabase ingress) and the
documented LangChain agent both want 8000 — in practice `start_all.sh` runs the agent on **8009**.

| Process / service | Port | Source | Notes |
|-------------------|------|--------|-------|
| RAGFlow backend API (`/v1/*`) | **9380** | `ragflow/conf/service_conf.yaml` | Flask. Liveness check used by `start_all.sh`: `/v1/system/version` (dedicated health route: `/v1/system/ping`) |
| RAGFlow admin | 9381 | service_conf | |
| RAGFlow MCP server (`/mcp/`) | **9382** | `mcp/server/server.py` | streamable-http; `--mode self-host --api-key …` |
| RAGFlow frontend (dev) | 3001 | `how_to_start.md` | Vue/Vite per docs; `web/` is actually React |
| LangChain agent FastAPI (`/chat`,`/health`) | **8000** (docs) / **8009** (actual) | `how_to_start.md` vs `scripts/start_all.sh` | 📐 code absent; real `/health` returns `{"ok": true}` |
| Qdrant (Phase-3 vector cache) | 6333 | proposal | optional; in-memory fallback otherwise |
| **Supabase** Kong gateway | **8000** / 8443 | `supabase-project/docker-compose.yml` | single ingress for all Supabase APIs |
| Supabase pooler (Supavisor) | 5432 (session) / **6543** (transaction) | docker-compose | app DB entrypoint; **db itself is internal, not published** |
| Supabase analytics (Logflare) | 4000 | docker-compose | |
| Supabase internal (via Kong) | auth 9999 · rest 3000 · storage 5000 · meta 8080 · functions 9000 · realtime 4000 | docker-compose | not published directly |
| **A2A test** agent-alpha/beta/gamma | 8010 / 8011 / 8012 → 8000 | `docker-compose.test.yml` | FastAPI demo agents |
| A2A test postgres (pgvector) | 5433 → 5432 | docker-compose.test.yml | `pgvector/pgvector:pg16` |
| A2A test redis | 6380 → 6379 | docker-compose.test.yml | declared, unused by demo code |
| A2A test PostgREST | 3000 | docker-compose.test.yml | stripped Supabase REST stand-in |

See [`supabase-stack.md`](supabase-stack.md) and [`ragflow-capability-layer.md`](ragflow-capability-layer.md)
for the full service inventories, and [`testing-and-development.md`](testing-and-development.md) for
how these come up together.
