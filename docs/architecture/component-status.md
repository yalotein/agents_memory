# Component Status & Reality Check

**Read this before trusting any other doc — including the project's own design docs.**

This repo (`new-update` branch) is a **partial snapshot**: the design docs under `ragflow/*.md`
describe the *full* system, but a large part of that system's code is **not vendored in this
checkout**. The design docs were also authored on a different machine (paths under
`/home/xiaozhou/…`), so they reference files and absolute paths that don't exist here.

Treat the design docs as **intent**, and this page as the **ground truth** about what is present.

> A full **production-readiness code review** (2026-06-17) corroborates and extends the gaps below —
> see [`../review/2026-06-17-production-readiness/`](../review/2026-06-17-production-readiness/README.md)
> for 78 verified findings (notably: committed secrets and an MCP arbitrary-file-read).

## Status matrix

Legend: ✅ implemented · 🟡 partial/stub · 📐 design-only (code absent) · 🔌 vendored

| Component | Status | Where | Reality |
|-----------|:------:|-------|---------|
| RAGFlow engine (`/v1` API, deepdoc, agent engine) | 🔌✅ | `ragflow/` | Vendored and present. |
| RAGFlow **MCP server** (49 tools) | ✅ | `ragflow/mcp/server/server.py` | Present; 25 `ragflow_*` (SDK) + 24 locally-added `ragflow_web_*` (incl. PDF annotations). |
| RAGFlow `rag/` module (embeddings, `task_executor`) | 📐 | — | **Absent.** Referenced by run scripts + `TIMEOUT_CONFIG_CHANGES.md`, but the dir isn't in this checkout. |
| RAGFlow Vue frontend (`knowledge/frontend-vue`) | 📐 | — | **Absent.** `LEGACY_NEXT.md`/`MIGRATION_VUE.md` claim a React→Vue migration; the tree still ships React `web/` and has no `knowledge/`. |
| **LangGraph/LangChain orchestrator** (`langchain_agent/`: `enhanced_agent_runner`, `supabase_memory`, `ragflow_mcp`, `agent_graph`, `checkpointer`, `cache_sync`, FastAPI `api.py`) | 📐 | — | **Absent.** This is the heart of Layer 2 and it is entirely design-stage in this checkout (verified `ls`/`find`). |
| Agent hardening: cache / rate-limit / tracing / errors | ✅🟡 | `extensions/custom_services/langchain_agent/` | Present & runnable. Now an **importable package** (P1): `__init__.py` added and discovered by the root `pyproject.toml`, so the path is `extensions.custom_services.langchain_agent.*`. Still 🟡 — the cross-module imports of the absent `langchain_agent.{supabase_memory,ragflow_mcp}` siblings and the L3 vector cache remain stubs/broken. See [`agent-services.md`](agent-services.md). |
| Packaging & tooling (`pyproject.toml`, lint/test config) | ✅ | `pyproject.toml` | **New (P1).** PEP 621 metadata (`agents-memory` 0.1.0, `requires-python>=3.11`) + setuptools `packages.find` (`include = ["extensions*"]`) + `[tool.ruff]` + `[tool.pytest.ini_options]`. `pip install -e .[dev]` is the dev setup; `ragflow/` and `supabase-project/` are excluded from both ruff and pytest. |
| A2A **protocol** (wire format, auth, dispatch) | ✅ | `extensions/testing/demo_agent/main.py` | The real implementation lives in the *demo agent*. |
| A2A `extensions/a2a/` package (`server`, `registry`, `client`, `models`) | 📐 | — | **Absent** — only `skills.py` exists. `test_a2a_integration.py` imports these and therefore **cannot be collected**. |
| A2A `SkillRegistry` | ✅🟡 | `extensions/a2a/skills.py` | Registry works; built-in skills return placeholder data; not wired into the demo agent. |
| A2A test environment (3 agents + infra) | ✅ | `docker-compose.test.yml`, `tests/test_real_a2a.py` | Builds & runs; `test_real_a2a.py` drives it over HTTP. |
| Claude Code skills (request entry) | 🟡📐 | `extensions/claude-code-skills/auto_commit.py` | Only a **git automation** helper exists. The "skill builds a structured request → calls orchestrator" flow is unimplemented. |
| Self-hosted Supabase stack | 🔌✅ | `supabase-project/` | Vendored official stack; present and bootable. |
| App DB schema (`agent_requests`, `session_history`, `document_vectors` …) | ✅ | `scripts/init-db.sql` | Present, but **not** auto-mounted by Supabase compose — applied separately. |
| User → RAGFlow **provisioning** | ✅🟡 | `scripts/{create_provisioning_table.sql,setup_provisioning.py,supabase_login.py}` | Works, but the scripts hardcode a **hosted/cloud** Supabase project + `AGENT_URL:8009`, inconsistent with the self-hosted stack on `localhost:8000`. |
| Memory tables (checkpointer / store / `interaction_events`) | 📐 | — | DDL is owned by the (absent) orchestrator; only the Postgres host for them is present. |

## Known doc ↔ code drift (don't get tripped up)

1. **Machine-specific paths (mostly fixed in P1).** `scripts/start_all.sh` now computes
   `REPO_ROOT` via `git rev-parse --show-toplevel` (with a `dirname` fallback) and honors
   `RAGFLOW_DIR` / `AGENT_DIR` / `CONDA_ENV` / `CONDA_ACTIVATE` env overrides instead of hardcoded
   `/home/xiaozhou/...`. Still hardcoded: `scripts/stop_all.sh` (`cd /home/xiaozhou/Projects/ragflow`),
   plus `how_to_start.md`, `tests/test_real_a2a.py`, `configure_timeout.sh` and all five
   `docs/plans/*.md` (which also reference `/home/xiaozhou/Softwares/anaconda3`). Adapt those before
   they run. This checkout is at `/home/frankji/Projects/Yalotein/agents_memory`.
2. **Agent port 8008 vs 8009.** All five plan docs (and `how_to_start.md`) say port 8008; the **real**
   port is **8009** (`start_all.sh` sets `LANGCHAIN_AGENT_PORT=8009`, `chat_with_agent.py` uses it) —
   8008 is stale. Comment in `start_all.sh`: 8009 avoids a Patroni conflict.
3. **`start_all.sh` doesn't start much.** Despite `QUICK_START.md` claiming it auto-starts
   Docker + RAGFlow + MCP + agent, the script only **precondition-checks** RAGFlow (:9380) and MCP
   (:9382) and `exit 1`s if they're down, then launches just the LangChain agent.
4. **Invalid Postgres DDL.** `extensions/testing/demo_agent/sql/init.sql` uses MySQL-style inline
   `INDEX` clauses inside `CREATE TABLE` — invalid in Postgres; it will fail when `pgvector/pg16`
   runs it as an init script.
5. **A2A auth is a prefix check only.** The demo server accepts any `X-Agent-API-Key` starting with
   `sk_a2a_`; the `acl` block in `config/test_agents.yaml` is **not enforced**.
6. **Two `/a2a/skills`, two "skill" concepts.** `extensions/a2a/skills.py` (`SkillRegistry`) and the
   demo agent's hardcoded `/a2a/skills` are separate; and "skill" also means a Claude Code skill.
   Don't conflate them.
7. **Provisioning scripts target the cloud, not the local stack.** `setup_provisioning.py` /
   `supabase_login.py` hardcode a public hosted project URL + publishable key + a long-lived test
   JWT, not the self-hosted Supabase on `localhost:8000`.
8. **The Phase-1 blocker.** `todo.md` records RAGFlow parsing/embedding failing with
   `Fail to bind embedding model: 'NoneType' object is not iterable`, which blocks end-to-end
   retrieval, `ragflow_add_chunk`, and `ragflow_retrieval`. Resolve this before expecting real RAG.
9. **Conflicting "done" claims.** The optimization proposal's appendix says agent Phases 1–3 are
   100% test-passing (author's env); `todo.md` shows the integration still blocked at Phase 1 and the
   orchestrator (Phase 2) not started.

## What this means for an agent working here

- The run scripts are now portable: `start_all.sh` derives `REPO_ROOT` and takes `RAGFLOW_DIR` /
  `CONDA_ENV` overrides, and the agent listens on **8009**. If a *plan or design doc* still tells you
  to run something under `/home/xiaozhou/...` or on port 8008 (or `stop_all.sh`, still hardcoded),
  **adapt it** and note the correction.
- If you go looking for `ragflow/langchain_agent/`, `ragflow/rag/`, `extensions/a2a/server.py`, or a
  Vue frontend — they aren't here. Decide whether your task needs them vendored/written first.
- When you implement one of the 📐 items, **flip its status in this table** in the same change.
