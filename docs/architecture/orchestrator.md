# Layer 2 — LangGraph/LangChain Orchestrator

> **Status:** 🟡 **front door real, agent implementation partial and not release-accepted.** The
> auth/login seam, deterministic memory mode, and optional LangGraph recall/respond/persist mode
> are implemented. The LangGraph mode retrieves workspace corpus passages and can request
> additional read-only `ragflow_retrieval` calls; both go through `repo.search_corpus` on the
> workspace index (rescue P10-7), not RAGFlow MCP. Hermetic contracts cover
> tool-call bounds, server-fixed workspace retrieval, citation validation, and fail-closed behavior. Live
> provider acceptance, durable checkpoints, and the full designed brain remain outstanding;
> see [component status](component-status.md) and the [component status](component-status.md) and current [workspace route audit](ragflow-workspace-route-audit.md).

The intended orchestrator is the **stateful brain** of the platform: it sits between Claude Code skills
(entry) and the RAGFlow MCP server (capability), runs the multi-agent graph, and **owns all
memory**. This doc captures its intended design so that whoever vendors/writes it has the contract.

Sources: `ragflow/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md` (master design, ~2,750 lines),
`ragflow/how_to_start.md` §5, `ragflow/memory.md`, `ragflow/todo.md`.

## Intended package layout (`ragflow/langchain_agent/`)

```
langchain_agent/
├── agent_runner.py          TrueAgent — legacy AgentExecutor path (to be replaced)
├── enhanced_agent_runner.py create_enhanced_agent(...) — LangGraph-based replacement
├── agent_state.py           AgentState TypedDict, StateKeys, NodeNames
├── agent_nodes.py           router + agent/tool nodes
├── agent_graph.py           RagflowAgentGraph (StateGraph wiring, conditional edges)
├── enhanced_agent_graph.py  adds enable_cache
├── checkpointer.py          create_checkpointer(use_postgres=bool)
├── cache_sync.py            CacheSyncService (Phase 3)
├── vector_cache.py / vector_cache_v2.py   Qdrant + in-memory dual-mode cache
├── (MCP client)            RagflowMcpClient — not shipped; retrieval uses the workspace index
├── rls_memory.py            RLS-based history store (legacy; proposal name changed here)
├── config.py / models.py / api.py (FastAPI)
├── checkpoint_schema.sql    Postgres checkpoint DDL
└── tests/
```

Intended public API (`how_to_start.md` lines 235–262):
```python
from enhanced_agent_runner import create_enhanced_agent
from rls_memory import RlsMemory
from mcp_client import RagflowMcpClient  # design only; never shipped
from config import Settings

agent = create_enhanced_agent(
    settings=Settings(),
    memory=RlsMemory(...),
    ragflow=RagflowMcpClient(...),
    use_cache=True,      # Phase 3 vector cache
    use_postgres=True,   # Phase 1 Postgres checkpointer
)
result = await agent.run_agent_turn(jwt=..., session_id=..., message=..., debug=True)
print(result["answer"])
```

## Why the rework (problems in the prior implementation)

The proposal diagnoses the original `langchain_agent` and prescribes fixes:

1. History stored via Postgres RLS (`RlsMemory`) instead of LangChain's
   `BaseChatMessageHistory` → can't use `RunnableWithMessageHistory`, no semantic search/summary.
   **Fix:** implement a Postgres `BaseChatMessageHistory`.
2. Legacy `AgentExecutor` + `create_openai_tools_agent` instead of modern `create_agent` → no
   checkpoint persistence, no time-travel, no state machine. **Fix:** migrate to `create_agent` +
   `PostgresSaver` with a custom `AgentState` and `thread_id` config.
3. RAG recall calls `ragflow_sessions_ask` directly → latency, no local caching/transparency.
   **Fix:** local retrieval + vector cache.
4. No long-term memory / summarization. **Fix:** add a `PostgresStore`-backed store.

## The three optimization phases

| Phase | Theme | What it adds | Target coverage |
|------:|-------|--------------|:---:|
| **1** | State management / checkpointer | `BaseChatMessageHistory` standardization (1.1) + migrate to `create_agent`/`PostgresSaver` (1.2). Resumable checkpoints, time-travel debugging. Dual-mode: `create_checkpointer(use_postgres=False)` = `InMemorySaver` (dev) → `True` = `PostgresSaver` (Postgres). | 60→70% |
| **2** | Query optimization | (a) query preprocessing/classification — skip retrieval for chitchat, rewrite query; (b) response quality validation — re-retrieve if relevance < 0.6 or faithfulness < 0.7; (c) degradation — on RAGFlow timeout use cache, on connection error fall back to pure-LLM. | 75% |
| **3** | Vector caching | Qdrant (:6333) as a semantic result cache (24h TTL, version-tied invalidation, warming + incremental sync). **Reality:** qdrant-client 1.17 breaks on Python 3.10, so `vector_cache_v2.py` adds an automatic in-memory exact-match fallback. | hit rate > 60%, P50 −20% |

The proposal also outlines Phase 0 (benchmarking), Phase 4 (long-term memory via Store, conversation
summarization every 10 turns, user profiles, optional multi-agent team), and Phase 5 (production).

## The multi-agent graph (target)

`todo.md` §4.2 specifies a minimal LangGraph graph, all nodes reusing the same RAGFlow MCP tools and
the [memory layers](memory-and-persistence.md):

```
Router → Ingestion → Retrieval → Writer → Verifier
```

## Agent modes & destructive-tool gating

- **`AGENT_MODE`** = `openai-tools` (default, native tool-calling) or `react` (ReAct loop).
- **Destructive-tool gating:** `ALLOW_DESTRUCTIVE_TOOLS=false` on the agent side; the MCP server has
  the parallel `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true`. Delete tools require both the env
  allowlist **and** an explicit `confirm` argument.

## Auth seam (REAL) — the orchestrator front door

> **This is the first piece of Layer 2 that actually runs.** The service owns sign-in and
> verifies identity; a client just talks to the backend. Identity is native (owner decision 7,
> rescue P5-2): no external identity provider, no JWT plane.

**Where:** `extensions/custom_services/langchain_agent/`
- `auth/live_principal.py` — the one bearer resolver for every route. `Bearer sk_am_…` → the
  hashed `api_keys` lookup plus a live membership check for team keys (a removed member gets
  404 at once); `Bearer ams_…` → a native session (migration 0014) checked in Postgres on every
  request, so a revoked session or a disabled account is 401 at once; any other bearer → 401
  `UNAUTHORIZED` with no network call.
- `app_routes_auth.py` — `/am/v1/auth/*`: email and password sign-in opens an 8-hour `ams_`
  session (no refresh token), sign-out revokes it, one-time links (magic, reset, invite) go
  through the mail adapter, and `GET /am/v1/me` answers `{user_id, email, auth_method
  (session|key), key_kind, pinned_workspace_id}`.

**`create_app()` factory** (`app.py`) mounts the routes **and wires the existing hardening
middleware** ([`agent-services.md`](agent-services.md)): `tracing.add_tracing`,
`error_handlers.add_error_handlers`, and `rate_limit` (`rate_limit` re-exports
`rate_limit_buckets` and `circuit_breaker`, and `tracing` re-exports `tracing_models`). Routes:

| Route | Auth | Body / params | Returns |
|---|---|---|---|
| `POST /am/v1/auth/session` (alias `POST /login`) | none | `{email, password}` | `{access_token (ams_), token_type, expires_at, user_id, email}` |
| `POST /am/v1/auth/magic-link` (alias `POST /magic-link`) | none | `{email}` | 202; the link is mailed to an active account |
| `POST /am/v1/keys` (alias `POST /provision-key`) | **Bearer** (personal) | `{label?, host?}` | mints a plaintext `sk_am_` key (returned once); 10-active-key cap → **409** |
| `GET /am/v1/keys` (alias `GET /keys`) | **Bearer** (personal) | `include_revoked?` | `{keys: [...]}` metadata only — plaintext is never stored or re-returned |
| `GET /am/v1/me` (alias `GET /tenant`) | **Bearer** | — | `{user_id, email, auth_method, key_kind, pinned_workspace_id}` |
| `POST /agent` | **Bearer** | `{message, session_id}` | M6 slice `{status, response, recalled, recorded_memory_id, …}` |
| `GET /health` | none | — | `{"status": "ok", "service": "langchain-agent"}` |

All Bearer routes go through `live_principal.require_live_principal`; a missing or unknown
credential is 401.

**Credential split (changed 2026-09-27: PostgreSQL-native auth is primary).** Every Bearer route
now goes through `require_principal`, which dispatches on credential shape: **`Bearer sk_am_…`
→ the Postgres key plane (primary)** — verified against `agents_memory.api_keys` via
`AGENTS_MEMORY_DSN` (sha256 hash lookup, constant-time compare), yielding the principal with
`tenant == user == key identity`; **`Bearer ams_…` → a native session**; any other Bearer is 401.
`/provision-key` and the `/keys` family accept keys and sessions (a key holder manages siblings of
its own `(tenant, user)` namespace — no trust boundary crossed), which keeps key management
usable in Postgres-only deployments; `am --profile local --as <name> keys create` (DSN-direct) is
the bootstrap that needs no server at all. **One error envelope (rescue P4-2):** every route,
the Web gateway and the MCP tools answer
`{"error": {code, message, message_zh, request_id, details}}`, with the code, HTTP status, CLI
exit and EN/ZH text taken from the one catalog,
[`extensions/memory/error_catalog.py`](../../extensions/memory/error_catalog.py) (contract
section 7). `message` follows `Accept-Language`, then the `am_ui_language` cookie, then EN;
`request_id` equals the `X-Request-ID` header; request validation is a 400 `VALIDATION_ERROR`
whose `details.fields` names fields without echoing values. `create_app()` always registers the
error handlers and wires tracing and rate limiting
(the unwired `unified_cache` was deleted 2026-11-20). The wired middleware exposes two
unauthenticated internals: `GET /_internal/rate_limit_stats` and `GET /_internal/trace_info`.

**`POST /agent` runs the M6 minimal orchestrator slice, not the full brain.** It authenticates,
resolves the tenant and the M4 canonical principal, then runs one deterministic, LLM-free agent
step (`orchestrator.run_agent_step`): recall memories scoped `(principal_id, thread_id)` through the
shared memory repo seam, compose the response from the recalled evidence, and persist the
interaction. Fail-closed per M4: missing `session_id` scope → 400; unauthenticated → 401. The
LangGraph runner (still design-stage, see the rest of this doc) later replaces the response
composition behind the same recall/persist contract; the seam already gives it
`claims`/`tenant_id`/`principal`. Verified end-to-end by `tests/test_orchestrator_slice_e2e.py`.

**Run it:** `python -m extensions.custom_services.langchain_agent` serves on `:8009` (uvicorn;
`AGENT_PORT` overrides). Config from env: **`AGENTS_MEMORY_DSN` is the only required variable** —
it backs the `sk_am_` key plane, the M6 recall/persist step, and the key-management routes.
Emailed links need the mail settings (`MAIL_BACKEND`). Target Postgres: **18.x** (verified on 18.4).

## FastAPI service (intended agent body — design)

The auth seam above is the *real* front door; the **agent execution body** behind `POST /agent` is
still design-only. The original proposal sketched a standalone agent service (`how_to_start.md`
201–229):
```bash
uvicorn api:app --host 0.0.0.0 --port 8000 --reload   # docs; the real seam uses 8009
```
- `POST /chat` — the proposal's name for what is now `POST /agent` (body `{message, session_id}`,
  header `Authorization: Bearer <jwt>`); the seam already authenticates it.
- Integration modes (intended): standalone, mounted router (`app.mount("/agent", agent_router)`), or
  direct `create_enhanced_agent(...)`.

This `:8009` agent is **distinct** from RAGFlow backend `:9380` and the RAGFlow MCP server `:9382`.
Ports: [`repository-layout.md`](repository-layout.md).

## How it owns memory & calls RAGFlow

- **Memory:** `PostgresSaver` (checkpoints), `PostgresStore` (long-term), and a custom
  `interaction_events` audit table — all in Postgres.
  Full model in [`memory-and-persistence.md`](memory-and-persistence.md).
- **Capability (design):** loads RAGFlow tools via `load_mcp_tools` against RAGFlow MCP (:9382).
  The shipped agent instead retrieves through `repo.search_corpus` with the workspace token.
- **LLM:** OpenRouter (`anthropic/claude-sonnet-4-5`).
- **Skill contract:** accepts `{tenant_id,user_id,thread_id,task_type,inputs,ragflow.dataset_scope,
  output_policy}` and returns `{status,thread_id,answer_markdown,citations[],artifacts[]}`.

## Status & open questions

- The **auth/login seam is implemented and tested** (see above); the orchestrator **agent body**
  (LangGraph runner, memory, MCP capability) is **not in this checkout** — vendor or write it behind
  the verified `POST /agent` route before Layer 2 actually answers.
- Two roadmaps disagree on status; see [`overview.md`](overview.md). `todo.md` shows Phase 2 not
  started and Phase 1 integration blocked by the RAGFlow embedding-bind error.
- Open design questions (`todo.md`): artifact store choice, MVP write boundary, dataset-scope
  routing, MCP auth mode, structured-output enforcement, `thread_id` ↔ RAGFlow conversation linkage.
- Postgres checkpoint persistence needs `checkpoint_schema.sql` run manually.
