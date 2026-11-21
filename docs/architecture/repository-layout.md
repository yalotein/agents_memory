# Repository Layout, Branches & Runtime Topology

## Top-level map

```
agents_memory/
├── ragflow/                  🔌 vendored RAGFlow engine — upstream v0.27.2 (record: ragflow/UPSTREAM.md)
│   ├── api/                  Flask /v1 API server (ragflow_server.py, :9380) + restful_apis blueprints
│   ├── mcp/server/server.py  vendored MCP server (:9382) — upstream's 3 tools: ragflow_retrieval /
│   │                         ragflow_list_datasets / ragflow_list_chats, thin proxies to /api/v1/*.
│   │                         (The old locally-extended 49-tool server survives only in git history;
│   │                         its lost file-ingest verbs were rebuilt on the platform's own MCP server.)
│   ├── agent/                RAGFlow's OWN canvas/agent engine (separate from our orchestrator)
│   ├── deepdoc/              document parsing/vision (pdf, docx, xlsx, html, OCR …)
│   ├── web/                  React + UmiJS frontend (the one actually present; the Vue app is NOT in this checkout)
│   ├── conf/service_conf.yaml  ports + infra hosts (mysql/redis/es/minio)
│   ├── memory.md             ★ historical memory design reference
│   ├── todo.md               ★ historical MCP × skills × orchestrator roadmap
│   ├── RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md  ★ agent optimization design (Phases 1–3)
│   ├── UPSTREAM.md           ★ vendored-version record (v0.27.2 sync, commit 7afd3f2)
│   ├── how_to_start.md       upstream run guide (for a different frontend/deployment layout)
│   └── {LEGACY_NEXT,MIGRATION_VUE,TIMEOUT_CONFIG_CHANGES}.md  local-mod notes (some stale)
│
├── extensions/               ✅ the custom code that makes this "agents_memory", not plain RAGFlow
│   ├── memory/               ★ memory + provenance wedge: FastMCP server (29 tools, stdio), event-sourced
│   │                         repo + migrations, `am` CLI, teams / retention / corpus verbs
│   ├── auth/                 shared sk_am_ API-key seam (apikey.py, principal.py)
│   ├── a2a/                  📐 design-only package (README/__init__; server/registry/client absent —
│   │                         the demo-skill contract lives at testing/a2a_skills_contract.py)
│   ├── claude-code-skills/   memory/ skill (SKILL.md + MCP-stdio client) + auto_commit.py
│   ├── custom_services/langchain_agent/    the :8009 FastAPI app: auth seam + /agent slice + hardening
│   └── testing/              demo_agent/ (FastAPI reference A2A agent), a2a_skills_contract.py, test fleet
│
├── scripts/                  ✅ ops: start_all/stop_all, gen_secrets.sh + secrets.sh, seed_demo_data.py,
│                                supabase_login.py, chat_with_agent.py, interactive_test.py, ci/, security/
├── tests/                    ✅ unit + contract suites (incl. tests/extensions, tests/security)
├── config/test_agents.yaml   ✅ A2A agent registry + ACL for the test env
├── docker-compose.test.yml   ✅ the 3-agent A2A test environment (loopback-only publishes)
├── setup.py                  ✅ wheel-hygiene override (keeps test_* modules out of the built wheel)
├── docs/                     ✅ architecture/ (this), usage/, plans/, changelogs/, issues/, learning/,
│                                practices/, review/ — map: docs/index.md
├── scripts/gate_local.sh     ✅ the local release gate (no hosted CI): ruff, secret scan, suites, coverage, real-Postgres gates, image
├── pyproject.toml            ✅ PEP 621 packaging + ruff + pytest config (python >=3.13; `pip install -e .[dev]`)
├── .gitignore  LICENSE (MPL-2.0)  NOTICE
```

**Rule of thumb:** `ragflow/` is **vendored** — treat it as upstream and
keep local changes minimal and documented. The project's own identity lives in `extensions/`,
`scripts/`, `tests/`, `config/`, and the design docs under `ragflow/*.md`.

> **Current product path:** agents-memory handles login and workspace selection, then opens the
> vendored React/UmiJS RAGFlow UI through the workspace gateway. The gateway checks the selected
> workspace and uses a server-held RAGFlow credential. See [`component-status.md`](component-status.md)
> for the implemented entry and service boundaries.

## Branch landscape

`main` is the repository's canonical branch. Branch names and local/remote branch
availability change over time; inspect `git branch -a` before choosing a base, and
use the GitHub default branch unless a task explicitly targets another branch.

## Tooling & runtimes

A root **`pyproject.toml`** is committed: PEP 621 metadata for the `agents-memory`
distribution (0.1.0, `requires-python>=3.13`), setuptools `packages.find` with `include = ["extensions*"]`,
plus `[tool.ruff]` and `[tool.pytest.ini_options]`; `setup.py` exists only as a wheel-hygiene
override (keeps `test_*`/`conftest` out of the built wheel). Core runtime dependencies:
`fastapi`, `pydantic`, `pyjwt`, `httpx`, `requests`, `sqlalchemy>=2`, `psycopg[binary]>=3`,
`mcp>=1.2,<2`. The dev setup is `pip install -e .[dev]` (adds the pinned `ruff==0.16.9`,
`pytest`, `pytest-asyncio`, `pytest-cov`, `pyyaml`, `uvicorn`); the distribution also
exposes the `am` console script (`extensions.memory.cli:main`). Verified invocation from a
local checkout:

- **Python**: floor is **>=3.13** (`requires-python`); run with the repo `.venv`
  (`.venv/bin/python`, `.venv/bin/ruff`). The vendored docs' conda `ragflow` env is upstream
  guidance only, and the A2A demo agent images target **3.11** (`python:3.11-slim`).
- **Lint**: `.venv/bin/ruff check .` — ruff is pinned at exactly **0.16.9**, and
  `[tool.ruff.lint] select` enumerates that release's default rule set explicitly so upgrades
  become a deliberate, reviewed diff. `ragflow/` is excluded from both ruff and pytest.
- **Tests**: `.venv/bin/python -m pytest` — configured `testpaths` are `tests`,
  `extensions/testing`, `extensions/custom_services/langchain_agent`; `asyncio_mode = "auto"`;
  the unit-only selection is `-m "not e2e"` (the `e2e` marker requires a live fleet/network).
  CI also ratchets coverage over `extensions/` (`--cov-fail-under=27`).
- **Node**: The vendored RAGFlow frontend in `ragflow/web/` uses **pnpm** and React/UmiJS.
- **Containers**: **Docker Compose** drives the RAGFlow base infra
  (`ragflow/docker/docker-compose-base.yml`) and the A2A test env (`docker-compose.test.yml`).
  Supabase is external (the Pigsty deployment) — reached over its Kong gateway via `SUPABASE_URL`.
- **LLM gateway**: **OpenRouter** (`OPENROUTER_*`), default model `anthropic/claude-sonnet-4-5`.

The build system is **setuptools** (`build-backend = "setuptools.build_meta"`). Keep `CLAUDE.md`
commands and this section in sync when dependencies or tool config change.

## Runtime topology & ports (authoritative reference)

Distinct process groups. **Note the host-port collision on `8000`**: Kong (Supabase ingress) and the
documented LangChain agent both want 8000 — in practice the agent HTTP front door runs on **8009**.

| Process / service | Port | Source | Notes |
|-------------------|------|--------|-------|
| RAGFlow backend API (`/v1/*`) | **9380** | `ragflow/conf/service_conf.yaml` | Flask. Liveness check used by `start_all.sh`: `/v1/system/version` (dedicated health route: `/v1/system/ping`) |
| RAGFlow admin | 9381 | service_conf | |
| RAGFlow MCP server (`/mcp/`) | **9382** | `ragflow/mcp/server/server.py` | streamable-http + SSE; upstream **3-tool** server; `--mode self-host --api-key …` |
| **Platform MCP server** (memory wedge) | **stdio** (no TCP port) | `extensions/memory/server.py` | FastMCP, **29 tools**; run via `am mcp serve` (`python -m extensions.memory mcp serve`); auth via `sk_am_` keys / keyring |
| RAGFlow frontend (dev) | 9222 | `ragflow/web/` | React + UmiJS in this checkout; `ragflow/how_to_start.md` contains upstream guidance for a different Vue/Vite frontend |
| Agent HTTP front door (`/login`, `/agent`, `/health`, keys/teams) | **8009** | `extensions/custom_services/langchain_agent/app.py`, `scripts/start_all.sh` | REAL auth-seam app; `/health` → `{"status": "ok", …}`; the LLM/LangGraph agent body behind `/agent` is still a minimal deterministic slice |
| Qdrant (Phase-3 vector cache) | 6333 | proposal | optional; in-memory fallback otherwise |
| **Supabase** (external, Pigsty) | via `SUPABASE_URL` (e.g. `127.0.0.1:8000`) | env / Kong gateway | single ingress for all Supabase APIs; **not started by this repo** |
| Supabase analytics (Logflare) | 4000 | docker-compose | |
| Supabase internal (via Kong) | auth 9999 · rest 3000 · storage 5000 · meta 8080 · functions 9000 · realtime 4000 | docker-compose | not published directly |
| **A2A test** agent-alpha/beta/gamma | 8010 / 8011 / 8012 → 8000 (loopback `127.0.0.1` only) | `docker-compose.test.yml` | FastAPI demo agents (`python:3.11-slim`) |
| A2A test postgres (pgvector) | not published (compose network only) | docker-compose.test.yml | `pgvector/pgvector:pg16` |
| A2A test redis | not published (compose network only) | docker-compose.test.yml | declared, unused by demo code |
| A2A test PostgREST | 3000 | docker-compose.test.yml | stripped Supabase REST stand-in |

See [`supabase-stack.md`](supabase-stack.md) and [`ragflow-capability-layer.md`](ragflow-capability-layer.md)
for the full service inventories, and [`testing-and-development.md`](testing-and-development.md) for
how these come up together.
