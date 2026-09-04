# Component Status & Reality Check

**Read this before trusting any other doc — including the project's own design docs.**

This repo (`main` branch; `review-and-fix` for hardening work in progress) is a **partial snapshot**: the design docs under `ragflow/*.md`
describe the *full* system, but parts of that system's code are **not vendored in this
checkout**. The design docs were also authored on a different machine (paths under
a previous developer's machine-specific paths), so they reference files and absolute paths that don't exist here.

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
| RAGFlow `rag/` module (embeddings, `task_executor`) | 🔌✅ | `ragflow/rag/` | **Vendored from upstream RAGFlow v0.21.1** (real tree, not stubs). This unblocks the lightweight `api.db.db_models` import path and RAGFlow relational table creation. End-to-end retrieval still needs separate embedding/vector-store verification. |
| RAGFlow relational metadata tables in Supabase `ragflow` schema | ✅ | external Pigsty Supabase Postgres | **Created 2026-06-23** via standalone `init_database_tables()` as the `ragflow` role with `DB_TYPE=postgres` and `search_path=ragflow`: 23 tables in `ragflow`, 0 leaked to `public` or `agents_memory`. This covers relational metadata only; vector store, object store, and Redis remain RAGFlow infra. |
| RAGFlow Vue frontend (`knowledge/frontend-vue`) | 📐 | — | **Absent.** `LEGACY_NEXT.md`/`MIGRATION_VUE.md` claim a React→Vue migration; the tree still ships React `web/` and has no `knowledge/`. |
| **LangGraph/LangChain orchestrator — agent body** (`langchain_agent/`: `enhanced_agent_runner`, `supabase_memory`, `ragflow_mcp`, `agent_graph`, `checkpointer`, `cache_sync`) | 📐 | — | **Absent.** The full LangGraph execution brain of Layer 2 is still design-stage in this checkout (verified `ls`/`find`) — the LLM/RAG stage remains 📐. It will slot in behind the now-real `POST /agent` route (next rows), replacing the deterministic response composition while keeping the recall/persist contract. |
| **Orchestrator slice behind `/agent`** (M6: `orchestrator.run_agent_step`) | 🟡 | `extensions/custom_services/langchain_agent/orchestrator.py`, `app.py::_run_agent` | **Minimal real slice (2026-09-04).** `POST /agent` now runs one deterministic, LLM-free agent step: recall memories scoped `(principal_id, thread_id)` via the shared `MemoryRepo`/`Scope` seam → compose the response from the recalled evidence → `record_memory` the interaction (namespace `agent`, kind `episode`). Fail-closed per M4: unauthenticated → 401, missing `session_id` scope → 400, DSN unset → closed 500. Proven by `tests/test_orchestrator_slice_e2e.py` (persist → recall against real Postgres, wired into the CI `memory-gates` job). 🟡 not 🟢: deterministic echo + evidence only; no LangGraph graph, no LLM. |
| **User-auth seam** (login + Supabase-JWT verification + tenant resolution + app front door) | ✅ | `extensions/custom_services/langchain_agent/{auth/jwt_verify.py,auth/gotrue.py,auth/provisioning.py,app.py,__main__.py}` | **New — REAL & tested.** `create_app()` factory mounts `POST /login`, `POST /refresh`, `POST /magic-link` (OTP), `POST /provision-key` (Bearer; mints `sk_am_` key with `tenant=user=sub`), `GET /keys` (Bearer), `DELETE /keys/{key_id}` (Bearer), `GET /tenant` (Bearer), `POST /agent` (Bearer), `GET /health`, and wires the hardening middleware (tracing/error/rate-limit). JWT verification is **remote** — `GET {SUPABASE_URL}/auth/v1/user` against the external Pigsty Supabase (no local `JWT_SECRET`; fails closed); `sub` → tenant. `python -m extensions.custom_services.langchain_agent` serves `:8009`. Config from env (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `AGENT_PORT`, `AGENTS_MEMORY_DSN`). The agent **body** behind `/agent` is the M6 minimal slice 🟡 (row above) — real memory recall/persist, LLM stage still 📐. See [`orchestrator.md`](orchestrator.md#auth-seam-real-the-orchestrator-front-door). |
| Agent hardening: cache / rate-limit / tracing / errors | ✅🟡 | `extensions/custom_services/langchain_agent/` | Present & runnable. Now an **importable package** (P1): `__init__.py` added and discovered by the root `pyproject.toml`, so the path is `extensions.custom_services.langchain_agent.*`. Still 🟡 — the cross-module imports of the absent `langchain_agent.{supabase_memory,ragflow_mcp}` siblings and the L3 vector cache remain stubs/broken. See [`agent-services.md`](agent-services.md). |
| Packaging & tooling (`pyproject.toml`, lint/test config) | ✅ | `pyproject.toml` | **New (P1).** PEP 621 metadata (`agents-memory` 0.1.0, `requires-python>=3.11`) + setuptools `packages.find` (`include = ["extensions*"]`) + `[tool.ruff]` + `[tool.pytest.ini_options]`. `pip install -e .[dev]` is the dev setup; `ragflow/` is excluded from both ruff and pytest. |
| A2A **protocol** (wire format, auth, dispatch) | ✅ | `extensions/testing/demo_agent/main.py` | The real implementation lives in the *demo agent*. |
| A2A `extensions/a2a/` package (`server`, `registry`, `client`, `models`) | 📐 | — | **Absent** — only `skills.py` exists. `test_a2a_integration.py` imports these and therefore **cannot be collected**. |
| A2A `SkillRegistry` | ✅🟡 | `extensions/a2a/skills.py` | Registry works; built-in skills return placeholder data; not wired into the demo agent. |
| A2A test environment (3 agents + infra) | ✅ | `docker-compose.test.yml`, `tests/test_real_a2a.py` | Builds & runs; `test_real_a2a.py` drives it over HTTP. |
| Claude Code skills (request entry) | 🟡📐 | `extensions/claude-code-skills/auto_commit.py` | Only a **git automation** helper exists. The "skill builds a structured request → calls orchestrator" flow is unimplemented. |
| App DB schema (`agent_requests`, `session_history`, `document_vectors` …) | ✅ | `scripts/init-db.sql` | Present; applied separately against the external Pigsty Supabase Postgres. |
| User → RAGFlow **provisioning** | ✅ | `extensions/custom_services/langchain_agent/auth/provisioning.py`, `scripts/{create_provisioning_table.sql,supabase_login.py}` | **Now owned by the backend seam.** `auth/provisioning.py` does `sub`→`tenant_id` resolution (`tenant_for`); `provisioned` is always `False` (no service-role upsert). The client `supabase_login.py` brokers through the backend: it logs in via `POST {AGENT_URL}/login` (GoTrue fallback if the backend is unreachable) and saves `access_token`→`~/.supabase_jwt` + `refresh_token`→`~/.supabase_refresh`. No hardcoded hosted-project URL/keys remain (config from env; secret-scan rc=0). |
| Memory tables (checkpointer / store / `interaction_events`) | 📐 | — | DDL is owned by the (absent) orchestrator; only the Postgres host for them is present. |
| **Memory + provenance wedge — MCP server** | ✅ | `extensions/memory/server.py` | **New — REAL & tested (pilot-ready).** FastMCP server, the standalone front door (Approach C). `TOOL_ORDER` is **memory-verbs-first** (`start_investigation`, `record_finding`, `record_ruled_out`, `record_claim_provenance`, `recall_investigation`, `what_have_we_ruled_out`, `provenance_for`) with one `search_corpus` **mock** registered LAST. `python -m extensions.memory` serves over stdio. Auth + store + closed error envelope on every path. **Live stdio smoke** (`scripts/ci/smoke_live_stdio.py`) drives the real subprocess across two sessions. See [`memory-and-persistence.md`](memory-and-persistence.md#the-memory--provenance-wedge-real). |
| Memory wedge — **event-sourced store** (`investigation_events` + projections, `claim_provenance`, redactable `claim_content`, hashed `api_keys`) | ✅ | `extensions/memory/{repo.py,migrations/0001_initial.sql,migrate.py}` | **New — REAL.** Append-only event log is source of truth; projections rebuilt in the same txn. Lives in the Supabase `agents_memory` schema (never `public`); **two roles** — `am_migrate` (DDL) vs `am_app` (DML-only, `search_path=agents_memory`). Hard invariants tested live: cross-tenant/cross-user isolation → NOT_FOUND, idempotent replay, DSN-down → structured `MemoryStoreUnavailable`. |
| Memory wedge — **recall compression** (`recall_investigation` intelligence) | ✅ | `extensions/memory/recall.py` | **New — REAL.** Deterministic `select_salient` → four distinct axes (`what_matters_now`/`decided`/`still_open`/`why` with real citations) + optional injectable LLM narrative with a deterministic fallback (dormant — no key configured). Citation attachment assigns each claim to its single best-matching finding (no over-attach across near-duplicate findings). |
| Memory wedge — **shared API-key auth** | ✅ | `extensions/auth/apikey.py`, `extensions/memory/keymint.py` | **New — REAL.** Constant-time `hmac.compare_digest`, `sk_am_` prefix, sha256-**hashed** storage, `KeyStatus` revocation, key→`(tenant,user)` `Identity`. `am` is the authenticator/trust boundary — no Supabase user-JWT in this path. `keymint.py` owns the **only** INSERT path into `api_keys` (`mint_key`/`revoke_key`/`list_keys`) and threads `sub`/`label`/`host` for audit. Per-user hard cap of 10 active provisioned keys (`MAX_ACTIVE_KEYS_PER_SUB`) — `mint_key` raises `KeyLimitExceeded`, `/provision-key` maps to HTTP 409. `list_keys` capped at 500 rows. `migrations/0003_apikey_identity.sql` adds `sub`, `label`, `host`, `revoked_at`, `tenant_origin` columns + `(sub)` index + the `sub IS NOT NULL OR tenant_origin='legacy'` CHECK. |
| Memory wedge — **CI hard-gates** | ✅ | `.github/workflows/ci.yml` (`memory-gates`), `scripts/ci/run_memory_gates.sh` | **New — REAL.** Stands up throwaway Postgres, provisions both roles, runs isolation + idempotency + DSN-down gates. |
| Memory wedge — **CLI** (`am investigations`/`recall` + `am login`/`logout`/`keys`) | ✅ | `extensions/memory/cli.py` | **New — REAL.** `am investigations`/`recall` over `sk_am_` (T5) and `am login`/`logout`/`keys list`/`keys revoke` for one-tap login + key management (Phase 4). Credentials live at `~/.config/agents_memory/credentials.json` (mode 0600, overridable via `AGENTS_MEMORY_CREDENTIALS`); the file carries the user's own JWT + the provisioned `sk_am_` key only — no Supabase URL/anon key. Orchestrator URL via `AGENTS_MEMORY_ORCHESTRATOR_URL` (default `:8009`). |

## Known doc ↔ code drift (don't get tripped up)

*Drift ledger re-verified line by line on 2026-09-04 (review-and-fix M1). Items removed
below were re-checked against the code and deleted because they are fixed; kept items
were re-confirmed still true.*

1. **Machine-specific paths (mostly fixed).** `scripts/start_all.sh` and
   `scripts/stop_all.sh` both compute `REPO_ROOT` via `git rev-parse --show-toplevel`
   (with a `dirname` fallback) and honor `RAGFLOW_DIR` / `AGENT_DIR` / `CONDA_ENV` /
   `CONDA_ACTIVATE` / `AGENT_PID_FILE` env overrides — no hardcoded
   machine-specific paths remain in the run scripts (stop_all fixed 2026-09-04).
   `tests/test_real_a2a.py`, `ragflow/how_to_start.md`, and
   `ragflow/configure_timeout.sh` were re-checked 2026-09-04 and are clean too.
   Still stale: historical plan docs under `docs/plans/` (pre-2026-08), which also
   reference `$CONDA_PREFIX`. Adapt those before they run. This checkout is at
   `$REPO_ROOT`.
2. **Agent port 8008 vs 8009.** The **real** port is **8009** (`start_all.sh` exports
   `AGENT_PORT=8009`, matching `__main__.py`; 8009 avoids a Patroni conflict). Stale
   8008 references remain in historical plan docs (`REAL_TESTING_SUMMARY.md`,
   `RAGFLOW_AGENT_TEST_GUIDE.md`, the 2026-06-17 plan) and in
   `docs/architecture/testing-and-development.md:118`, which also cites a
   `QUICK_START.md` that **does not exist** — meta-drift. Re-confirmed 2026-09-04.
3. **`start_all.sh` doesn't start much.** It **precondition-checks** RAGFlow (:9380)
   and MCP (:9382) and `exit 1`s with exact remediation steps if either is down, then
   launches only the :8009 auth-seam app (verified alive + `/health` ==
   `{"status":"ok"}` before reporting success, pidfile written for `stop_all.sh`).
   The README Quick Start has stated this plainly since 2026-09-04 (tier c marked
   NOT runnable).
4. ~~**Invalid Postgres DDL.**~~ **Fixed — removed 2026-09-04.** Re-checked
   `extensions/testing/demo_agent/sql/init.sql`: it now uses valid Postgres DDL
   (`SERIAL`, standalone `CREATE INDEX IF NOT EXISTS`, `ON CONFLICT DO NOTHING`).
5. ~~**A2A auth is a prefix check only.**~~ **Fixed — removed 2026-09-04.** The demo
   server now loads the `acl` block from `config/test_agents.yaml`
   (`allowed_callers` → 403) and enforces per-caller keys with constant-time compare
   once any auth/ACL config exists; the `sk_a2a_` prefix check is only a documented
   fallback when nothing is configured.
6. ~~**Two `/a2a/skills`, two "skill" concepts.**~~ **Fixed — removed 2026-09-04.**
   The demo agent's `GET /a2a/skills` now sources the canonical list from
   `extensions/a2a/skills.py` (`get_demo_a2a_skills`), with an in-file fallback kept
   explicitly in sync — a single source of truth.
7. **Provisioning client now brokers through the backend (fixed).** `supabase_login.py` previously
   hardcoded a public hosted project URL + publishable key + a long-lived test JWT. It was
   **rewired** to call the orchestrator auth seam (`POST {AGENT_URL}/login`; `AGENT_URL` defaults to
   the local `:8009`), read all config from env, and contains no hardcoded hosted-project secrets
   (secret-scan rc=0). It keeps a direct-GoTrue fallback for when the backend is unreachable. The app
   talks to the external **Pigsty** Supabase via `SUPABASE_URL` + `SUPABASE_ANON_KEY` only — see
   [`SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md). Re-confirmed 2026-09-04.
8. **The Phase-1 retrieval blocker is separate from the table-init fix.** `ragflow/rag/` is now
   vendored and RAGFlow's 23 relational tables exist in the Supabase `ragflow` schema, but `ragflow/todo.md`
   still records parsing/embedding failing with `Fail to bind embedding model: 'NoneType' object is
   not iterable`, which blocks end-to-end retrieval, `ragflow_add_chunk`, and `ragflow_retrieval`.
   Resolve that before expecting real RAG. Re-confirmed 2026-09-04 (`ragflow/todo.md:230-233`).
9. **Conflicting "done" claims.** The optimization proposal's appendix says agent Phases 1–3 are
   100% test-passing (author's env); `todo.md` shows the integration still blocked at Phase 1 and the
   orchestrator (Phase 2) not started. Re-confirmed 2026-09-04.

## What this means for an agent working here

- The run scripts are now portable: `start_all.sh` and `stop_all.sh` derive `REPO_ROOT` and take `RAGFLOW_DIR` /
  `CONDA_ENV` overrides, and the agent listens on **8009**. If a *plan or design doc* still tells you
  to run something under a previous developer's machine-specific paths or on port 8008,
  **adapt it** and note the correction.
- If you go looking for `ragflow/langchain_agent/`, `extensions/a2a/server.py`, or a Vue frontend —
  they aren't here. Decide whether your task needs them vendored/written first.
- When you implement one of the 📐 items, **flip its status in this table** in the same change.
