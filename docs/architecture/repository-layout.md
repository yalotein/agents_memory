# Repository layout, tooling and ports

This page is a map of the repository: which folders hold copied RAGFlow code and which hold our
own code, which tools build and test it, and which port each process listens on. Read it when
you need to find something or when two services seem to fight over a port.

## Top-level map

```
agents_memory/
├── ragflow/                  Vendored RAGFlow engine, upstream v0.27.2 (record: ragflow/UPSTREAM.md)
│   ├── api/                  Flask /v1 API server (ragflow_server.py, :9380) and restful_apis blueprints
│   ├── mcp/server/server.py  RAGFlow's MCP server (:9382), upstream's 3 tools: ragflow_retrieval,
│   │                         ragflow_list_datasets, ragflow_list_chats (thin proxies to /api/v1/*)
│   ├── agent/                RAGFlow's own canvas/agent engine (separate from our assistant)
│   ├── deepdoc/              Document parsing and vision (pdf, docx, xlsx, html, OCR ...)
│   ├── web/                  RAGFlow's React + Vite frontend (the only frontend in this checkout)
│   ├── conf/service_conf.yaml  Ports and infrastructure hosts (mysql, redis, es, minio)
│   ├── memory.md             Historical memory design reference
│   ├── todo.md               Historical MCP, skills and assistant roadmap
│   ├── RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md  Assistant optimization design (phases 1-3)
│   ├── UPSTREAM.md           Which upstream version is vendored (v0.27.2 sync, commit 7afd3f2) and every local change
│   ├── how_to_start.md       Upstream run guide (for a different frontend and deployment layout)
│   └── {LEGACY_NEXT,MIGRATION_VUE,TIMEOUT_CONFIG_CHANGES}.md  Notes on local changes (some out of date)
│
├── agents_memory/           Our own code, the importable package (what makes this agents-memory)
│   ├── memory/               Memory service: MCP server (26 tools), Postgres store and
│   │                         migrations, the `am` CLI, teams, retention, document tools, Workbench (web/)
│   ├── auth/                 Shared sk_am_ access-key check (apikey.py, principal.py)
│   ├── claude-code-skills/   The agents-memory Skill (agents-memory/: SKILL.md and an MCP-stdio client)
│   ├── platform/             The FastAPI app on :8009 (sign-in, keys, teams, assistant, hardening)
│   │                         and the workspace gateway (gateway/)
│   └── testing/              demo_agent/ (reference A2A agent), a2a_skills_contract.py, A2A test fleet
├── extensions/               Checkout-only alias of agents_memory for agents-debate's gate (one file)
│
├── config/                   Checked-in settings: secrets.env.example (the template for secrets.env)
│                                and test_agents.yaml (A2A test fleet agents and access list)
├── deploy/                   Docker files: docker-compose.platform.yml (the platform stack),
│                                docker-compose.platform.ragflow.yml (joins a RAGFlow network),
│                                Dockerfile.platform and its requirements.platform.lock,
│                                docker-compose.test.yml (the 3-agent A2A test fleet, loopback only)
├── docs/                     All docs: architecture/ (this folder), usage/, plans/, changelogs/,
│                                issues/, learning/, practices/, review/, CONTRIBUTING.md,
│                                README_zh.md (Chinese README). Map: docs/index.md
├── scripts/                  Operations: platform_deploy.py, start_all/stop_all, gen_secrets.sh and
│                                secrets.sh, gate_local.sh, seed_demo_data.py, chat_with_agent.py,
│                                interactive_client.py, acceptance/, ci/, design/ (the shared
│                                contrast_check.py), security/
├── tests/                    Unit and contract suites (including tests/extensions, tests/security)
│   └── _support/             On the pytest `pythonpath`: ragflow_qa_support.py,
│                                agents_memory_policy.py (the repo-wide test policy plugin)
│                                and the fixtures the package's colocated tests share
│
├── README.md                 The front page (GitHub shows it)
├── AGENTS.md  CLAUDE.md      Short rules for coding agents; their tools read them from the root
├── pyproject.toml  setup.py  uv.lock   Packaging, ruff and pytest settings; setup.py keeps
│                                test_* modules out of the built wheel
├── .dockerignore             Docker builds use the repo root as their context
├── .gitignore  .gitattributes  LICENSE (MPL-2.0)  NOTICE
└── secrets.env               Your settings and passwords. Not in git; ./scripts/gen_secrets.sh
                                creates it from config/secrets.env.example
```

The root holds only folders and the files a tool needs at the root.
`tests/test_repository_layout.py` fails if a new file lands there; put it in the folder it
belongs to instead.

**Rule of thumb:** `ragflow/` is *vendored*, meaning it is a copy of upstream RAGFlow. Treat it
as upstream: keep local changes small and record each one in `ragflow/UPSTREAM.md`. The
project's own code lives in `agents_memory/`, `scripts/`, `tests/`, `config/` and `deploy/`.

RAGFlow's MCP server once had 49 tools added locally. That version survives only in git
history. Its file-upload tools were rebuilt on the agents-memory MCP server instead (see
[`component-status.md`](component-status.md)).

**How a person reaches RAGFlow:** agents-memory handles sign-in and workspace selection, then
opens the vendored RAGFlow web app through the workspace gateway. The gateway checks the
selected workspace and calls RAGFlow with a credential the server holds. Details are in
[`component-status.md`](component-status.md).

## Branches

`main` is the canonical branch. Other branch names come and go. Run `git branch -a` before you
choose a base, and use the GitHub default branch unless a task names another one.

## Tooling and runtimes

The root `pyproject.toml` describes the `agents-memory` package (version 0.3.0,
`requires-python>=3.13`). It uses setuptools (`build-backend = "setuptools.build_meta"`) and
finds packages with `include = ["agents_memory*"]`. It also holds the `[tool.ruff]` and
`[tool.pytest.ini_options]` settings. `setup.py` exists only to keep `test_*` and `conftest`
modules out of the built wheel.

The import package is `agents_memory` (it was `extensions` until rescue row 10.6). The root
`extensions/` folder is a checkout-only alias: `import extensions.X` and
`python -m extensions.X` resolve to the same modules as `agents_memory.X`, because
agents-debate's tier-2 gate still runs `python -m extensions.memory.provision`,
`extensions.memory.migrate`, `extensions.platform` and `extensions.memory.cli` from a checkout.
That gate starts only when `extensions/platform/app.py` exists, so that path stays as an
empty marker file. The wheel ships neither. New code and docs use `agents_memory`; delete
the folder once agents-debate does too.

The core runtime dependencies are `fastapi`, `pydantic`, `httpx`, `uvicorn`,
`sqlalchemy>=2`, `psycopg[binary]>=3`, `mcp>=1.2,<2` and `cryptography`. The optional `agent`
extra adds `langgraph>=1.2,<2`. Installing the package also installs the `am` command
(`agents_memory.memory.cli:main`).

For development, install everything with:

```bash
pip install -e ".[dev]"
```

This adds the `agent` extra, the exactly pinned `ruff==0.16.9`, `pytest`, `pytest-asyncio`,
`pytest-cov` and `pyyaml`.

| Tool | How it is used here |
|------|---------------------|
| **Python** | Version 3.13 or newer (`requires-python`). Run tools from the repo's `.venv` (`.venv/bin/python`, `.venv/bin/ruff`). The platform image uses `python:3.13-slim`; the A2A demo agent image uses `python:3.11-slim`. The conda `ragflow` environment in the vendored docs is upstream guidance only. |
| **Lint** | `.venv/bin/ruff check .`. Ruff is pinned at exactly 0.16.9, and `[tool.ruff.lint] select` lists that release's default rules one by one, so a ruff upgrade becomes a deliberate, reviewed change. `ragflow/` is excluded from ruff and pytest. |
| **Tests** | `.venv/bin/python -m pytest`. The configured `testpaths` are `tests`, `agents_memory/testing`, `agents_memory/platform`, `agents_memory/memory`, `agents_memory/auth` and `agents_memory/claude-code-skills/agents-memory`, with `asyncio_mode = "auto"`. Add `-m "not e2e"` to skip tests that need a live fleet or network. |
| **Local gate** | `bash scripts/gate_local.sh` runs lint, the secret scan, the suites, coverage, the real-Postgres gates and the image builds. There is no hosted CI. Coverage over `agents_memory/` must stay at or above `COV_FLOOR` (default 56) for the database-free unit run, and `COV_COMBINED_FLOOR` (default 87) for unit and database runs together. |
| **Node** | RAGFlow's frontend in `ragflow/web/` is React built with Vite. It installs with npm (`package-lock.json`; `npm ci` in `deploy/Dockerfile.platform`). |
| **Containers** | Docker Compose runs the platform (`deploy/docker-compose.platform.yml`), RAGFlow's base infrastructure (`ragflow/docker/docker-compose-base.yml`) and the A2A test fleet (`deploy/docker-compose.test.yml`). The memory store is any Postgres 15 or newer, reached through `AGENTS_MEMORY_DSN`; accounts live there too. |
| **LLM access** | The platform's own model calls (recall summaries and the optional assistant) read `OPENAI_API_KEY`/`OPENAI_BASE_URL` first, then `RAGFLOW_LLM_API_KEY`/`RAGFLOW_LLM_BASE_URL`. The model is `AGENTS_MEMORY_RECALL_MODEL` (default `anthropic/claude-3.5-haiku`); the assistant can override it with `AGENTS_MEMORY_AGENT_MODEL`. RAGFlow's chat model for each workspace is `OPENROUTER_CHAT_MODEL`, which has no default. |

When dependencies or tool settings change, update this section and the commands in `CLAUDE.md`
in the same change.

## Processes and ports

This table is the reference for ports. Some older docs put the agents-memory API on 8000 or
8008; it runs on **8009** (8009 avoids a clash with Patroni).

| Process or service | Port | Defined in | Notes |
|--------------------|------|------------|-------|
| RAGFlow backend API (`/v1/*`) | **9380** | `ragflow/conf/service_conf.yaml` | Flask. `start_all.sh` checks `/v1/system/version` to see if it is up; the dedicated health route is `/v1/system/ping`. |
| RAGFlow admin | 9381 | `ragflow/conf/service_conf.yaml` | |
| RAGFlow MCP server (`/mcp/`) | **9382** | `ragflow/mcp/server/server.py` | Streamable HTTP and SSE; upstream's 3-tool server; started with `--mode self-host --api-key …`. Operators only; agents-memory does not call it. |
| agents-memory MCP server | **stdio** (no TCP port) | `agents_memory/memory/server.py` | FastMCP, **26 tools**. Run with `am mcp serve` (`python -m agents_memory.memory mcp serve`). Authenticates with `sk_am_` keys or the keyring. |
| agents-memory MCP over HTTP | same as the API (`/am/v1/mcp/`) | `agents_memory/platform/mcp_http.py` | The same 26 tools over streamable HTTP. Bearer token only; each call runs as the caller. |
| agents-memory API (`/am/v1/...`, `/health`, `/ready`) | **8009** | `agents_memory/platform/app.py`, `agents_memory/platform/__main__.py`, `scripts/start_all.sh` | `python -m agents_memory.platform` serves it; `AGENT_PORT` changes the port. `/health` answers `{"status": "ok", …}`. In the Docker platform stack it is published on the host as `127.0.0.1:18080` (`AM_PLATFORM_PORT`, `AM_PLATFORM_BIND`). The assistant behind `/am/v1/agent/messages` is still a minimal fixed step by default. |
| Workspace gateway (Workbench and RAGFlow pages) | **18081** on the host (8010 in the container) | `agents_memory/platform/gateway/`, `deploy/docker-compose.platform.yml` | Change with `AM_GATEWAY_PORT` and `AM_GATEWAY_BIND`. Sessions are stored in `agents_memory.gateway_sessions`. Health check: `/healthz`. |
| RAGFlow frontend (development server) | 9222 | `ragflow/web/vite.config.ts` | React + Vite. `ragflow/how_to_start.md` describes a different, upstream Vue/Vite frontend. |
| Qdrant (vector cache, design only) | 6333 | optimization proposal | Not run by this repository; the design falls back to an in-memory cache. |
| A2A test agents alpha, beta, gamma | 8010 / 8011 / 8012 → 8000 (loopback `127.0.0.1` only) | `deploy/docker-compose.test.yml` | FastAPI demo agents (`python:3.11-slim`). |
| A2A test Postgres (pgvector) | not published (compose network only) | `deploy/docker-compose.test.yml` | `pgvector/pgvector:0.8.0-pg16` |
| A2A test Redis | not published (compose network only) | `deploy/docker-compose.test.yml` | `redis:7.4.5-alpine`; declared but not used by the demo code. |

See [`ragflow-capability-layer.md`](ragflow-capability-layer.md) for the full list of RAGFlow
services, and [`testing-and-development.md`](testing-and-development.md) for how these start
together.
