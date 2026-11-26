# Layer 2: the orchestrator

This page describes the orchestrator, the platform's HTTP service that signs people in,
checks every credential and runs agent steps. Read it if you work on the platform API or on
the agent. The first half covers what runs today; the second half keeps the original design
for the full LangGraph agent, which is not built yet.

**Status: the front door is real; the agent is partial.** Sign-in, access keys, the error
envelope and a deterministic memory step all work and are tested. An optional model-backed
LangGraph mode exists but has not passed live provider acceptance, and durable checkpoints
and the full designed agent are still missing. See [component status](component-status.md)
and the [workspace route audit](ragflow-workspace-route-audit.md).

## Terms used on this page

- A **workspace** is where documents and memories live. Each person has a personal workspace,
  and each team has one. In code a workspace is a *tenant*: `tenant_id` is the user id for a
  personal workspace and the team id for a team.
- An **access key** is a long-lived credential that starts with `sk_am_`. A *personal key*
  acts for its owner. A *team key* (also called a *pinned key*) is fixed to one team
  workspace.
- A **session** is what signing in with email and password gives you: a token that starts
  with `ams_` and lasts 8 hours.
- A **principal** is the resolved identity behind a request: who the user is and which
  workspace the request acts in.

## The front door: what runs today

The code lives in `agents_memory/platform/`.

### Run it

```bash
python -m agents_memory.platform
```

This starts the app with uvicorn on `127.0.0.1:8009`. `AGENT_PORT` changes the port and
`AGENT_HOST` changes the host; a host that is not loopback logs a warning, because the
service speaks plain HTTP with no TLS.

The only required setting is `AGENTS_MEMORY_DSN`, the Postgres connection string. It backs
the key and session checks, the agent step and every management route. The service reads it
from the environment or from `secrets.env`. Emailed links also need the mail settings
(`MAIL_BACKEND`). The target Postgres version is **18.x** (verified on 18.4).

Without `AGENTS_MEMORY_DSN`, the app still starts and `/health` answers, but every route that
needs the database answers 503 `STORE_UNAVAILABLE`.

The orchestrator on `:8009` is a different service from the RAGFlow backend (`:9380`) and
the RAGFlow MCP server (`:9382`). The full port table is in
[`repository-layout.md`](repository-layout.md).

### How a request is authenticated

Every authenticated route uses one resolver, `auth/live_principal.py`. It looks at the
`Authorization: Bearer ...` header:

| Bearer | What happens |
|---|---|
| `sk_am_…` (access key) | The key's sha256 hash is looked up in `agents_memory.api_keys` on every request. For a team key, the owner's team membership is checked live, so a removed member gets 404 at once. The key's `last_used_at` is then written, at most once every five minutes for one key. |
| `ams_…` (session) | The session is checked in Postgres on every request (migration 0014), so a revoked session or a disabled account gets 401 at once. |
| anything else | 401 `UNAUTHORIZED`, with no database or network call. |

Identity is native: there is no external identity provider and no JWT.

Routes use one of two checks built on that resolver:

- `require_live_principal` accepts personal keys, team keys and sessions. It guards
  `/am/v1/agent/messages`, `/am/v1/a2a/*`, `/am/v1/me` and the datasets routes.
- `require_personal_identity` also refuses team keys, with `PINNED_KEY_NOT_ALLOWED` (403).
  It guards the management routes: `/am/v1/keys*`, `/am/v1/teams*` and `/am/v1/invites*`.

### Routes

All product routes live under `/am/v1`. The 0.2 root aliases (`/login`, `/magic-link`,
`/provision-key`, `/keys`, `/tenant`, `/agent` and the others) were removed in 0.3.0 and
now answer 404; see [Upgrading to 0.3](../usage/upgrading-to-0.3.md).

| Route | Auth | Body or params | Returns |
|---|---|---|---|
| `POST /am/v1/auth/session` | none | `{email, password}` | `{access_token (ams_), token_type, expires_at, user_id, email}` |
| `DELETE /am/v1/auth/session` | session | — | 204; signs out (revokes the presented `ams_` session) |
| `POST /am/v1/auth/magic-link` | none | `{email}` | 202 for any address, sent before the mail; the link is mailed only to an active account, after the answer |
| `POST /am/v1/auth/magic-link/redeem` | none | `{token}` | a session, same body as sign-in |
| `POST /am/v1/auth/password` | none | `{token, password}` | 204; redeems an invite or reset link |
| `POST /am/v1/auth/password-reset` | none | `{email}` | 202 for any address, sent before the mail; a reset link is mailed only to an active account, after the answer |
| `POST /am/v1/auth/password-reset/confirm` | none | `{token, password}` | a session |
| `GET /am/v1/me` | Bearer | — | `{user_id, email, auth_method (session\|key), key_kind, pinned_workspace_id, language}`; `language` is `en`, `zh` or null |
| `PATCH /am/v1/me` | Bearer (personal) | `{language}` (`en` or `zh`) | `{user_id, language}`; mail to this person uses it first |
| `POST /am/v1/keys` | `ams_` session | `{label?, host?, workspace_id?, expires_days?, password}` | mints a plaintext `sk_am_` key, returned once; a key gets **403** `SESSION_REQUIRED`; 10 active keys per user, then **409** `KEY_LIMIT_REACHED` |
| `GET /am/v1/keys` | Bearer (personal) | `include_revoked?`, `limit`, `cursor` | `{keys: [{key_id, label, host, status, created_at, revoked_at, revoked_reason, expires_at, pinned_workspace_id, key_prefix, key_last4, last_used_at}], next_cursor}`, metadata only; the plaintext is never stored or returned again. `key_prefix` and `key_last4` are the key's shape and `last_used_at` when it was last verified. A key minted before migration 0025 never shows a shape, since a shape is written only when a key is minted or rotated; only its `last_used_at` is filled, when the key is next verified (`agents_memory/memory/keymint.py`: `mint_key` writes the shape, `mark_used` the last use) |
| `DELETE /am/v1/keys/{key_id}`, `POST /am/v1/keys/{key_id}/rotate` | Bearer (personal) | — | revoke, or replace with a new key |
| `POST /am/v1/agent/messages` | Bearer | `{thread_id, message, workspace_id?, prompt_template_id?}` | `{thread_id, reply, citations, recalled, memory_id, engine, workspace_id, usage, warnings, replayed}` |
| `GET /health` | none | — | `{"status": "ok", "service": "langchain-agent"}` |
| `GET /ready` | none | — | `{"status": "ready", ...}`, or 503 when the schema or the RAGFlow tenant settings are missing |

Sign-in rules: unknown email, a pending account and a wrong password all give the same 401;
a disabled account is 403 (only after the password matched); 10 failed sign-ins for one
email within 15 minutes give 429. Sessions have no refresh token: sign in again after
8 hours.

The app also mounts these route groups; their own docs describe them:

- `/am/v1/teams*` and `/am/v1/invites*`: teams, members, invites, transfer and retention
  ([accounts](../usage/accounts.md)).
- `/am/v1/workspaces` and `/am/v1/workspaces/{workspace_id}/datasets*`: workspaces and named
  datasets ([workspaces](../usage/workspaces-and-annotations.md)).
- `/am/v1/tools` and `/am/v1/tools/{name}`: the memory tools over HTTP.
- `/am/v1/mcp/`: remote MCP over streamable HTTP.
- `/am/v1/a2a/peers*`: the frozen relay to private-dialect A2A peers ([multi-agent A2A](multi-agent-a2a.md)).

### Errors

Every route, the Web gateway and the MCP tools answer errors in one shape:

```json
{"error": {"code": "...", "message": "...", "message_zh": "...", "request_id": "...", "details": {}}}
```

The code, HTTP status, CLI exit code and English and Chinese text all come from one
catalog, [`agents_memory/memory/error_catalog.py`](../../agents_memory/memory/error_catalog.py)
(interface contract section 7). `message` follows `Accept-Language`, then the
`am_ui_language` cookie, then English. `request_id` equals the `X-Request-ID` response
header. A request that fails validation is a 400 `VALIDATION_ERROR` whose `details.fields`
names the fields without echoing their values.

### Hardening middleware

`create_app()` in `app.py` wires tracing and rate limiting, then always registers the error
handlers. [`agent-services.md`](agent-services.md) describes all three. Tracing adds one
unauthenticated internal route, `GET /_internal/trace_info`; rate limiting adds none.

### The agent step

`POST /am/v1/agent/messages` runs one agent step (`orchestrator.run_agent_step`):

1. Authenticate the caller and resolve the workspace. `workspace_id` may name a team the
   caller belongs to, or `personal`; a team key always stays in its own team.
2. Recall up to 10 memories scoped to `(principal, thread_id)` through the shared memory
   repository, the same one the memory MCP server uses.
3. Answer.
4. Save the exchange as a memory (namespace `agent`, kind `episode`), so the next step on
   the same thread recalls it.

`AGENTS_MEMORY_AGENT_MODE` picks how step 3 answers:

- `memory` (the default) answers deterministically, with no model call: it echoes the
  message and lists the recalled memories.
- `llm` runs a LangGraph recall, respond and persist graph. It also searches the workspace's
  documents and lets the model ask for up to 3 more read-only `ragflow_retrieval` searches.
  Both searches go through `repo.search_corpus` on the workspace's own index, not through
  RAGFlow MCP. The model supplies only a question: it cannot choose datasets, list datasets
  or chats, or change anything. Answers must cite recalled memories or passages. If RAGFlow
  is down, the answer uses memory only and carries a warning.

In `llm` mode the model settings come from `OPENAI_API_KEY` and `OPENAI_BASE_URL` (or
`RAGFLOW_LLM_API_KEY` and `RAGFLOW_LLM_BASE_URL`), and the model from
`AGENTS_MEMORY_AGENT_MODEL`. `AGENTS_MEMORY_AGENT_DEADLINE_S` caps one whole step (default
60 seconds, clamped to 1-300). A model failure is 503 `MODEL_UNAVAILABLE`, never an empty
answer. `prompt_template_id` works only in `llm` mode; in `memory` mode it is a 409
`CONFLICT`.

A team key may drive the agent step. Under a team key, recall covers the whole team, every
saved memory keeps the writing member's `user_id`, and one `thread_id` is one conversation
that every member sees. There are no private per-member threads inside a team. Details:
[`agent-services.md`](agent-services.md#agent-step-under-a-team-key).

The end-to-end test is `tests/test_orchestrator_slice_e2e.py`.

## The original design (not built)

The rest of this page records the intended full agent, so that whoever builds it has the
contract. None of it is in this checkout: the intended package `ragflow/langchain_agent/`
is absent. The sources are `ragflow/RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md` (the
master design, about 2,750 lines), `ragflow/how_to_start.md` §5, `ragflow/memory.md` and
`ragflow/todo.md`.

In the design, the orchestrator is the stateful "brain" of the platform. It sits between
Claude Code skills (the entry point) and the RAGFlow MCP server (the capabilities), runs a
multi-agent graph, and owns all memory.

### Intended package layout (`ragflow/langchain_agent/`)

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
    use_cache=True,  # Phase 3 vector cache
    use_postgres=True,  # Phase 1 Postgres checkpointer
)
result = await agent.run_agent_turn(jwt=..., session_id=..., message=..., debug=True)
print(result["answer"])
```

### Problems the design set out to fix

The proposal found four problems in the original `langchain_agent`:

1. History was stored with Postgres row-level security (`RlsMemory`) instead of LangChain's
   `BaseChatMessageHistory`, so it could not use `RunnableWithMessageHistory`, semantic
   search or summaries. **Fix:** implement a Postgres `BaseChatMessageHistory`.
2. It used the legacy `AgentExecutor` and `create_openai_tools_agent` instead of
   `create_agent`, so it had no checkpoints, no time travel and no state machine. **Fix:**
   move to `create_agent` plus `PostgresSaver`, with a custom `AgentState` and a
   `thread_id` config.
3. Recall called `ragflow_sessions_ask` directly, which was slow and gave no local cache or
   visibility. **Fix:** local retrieval plus a vector cache.
4. There was no long-term memory or summarization. **Fix:** add a `PostgresStore`-backed
   store.

### Planned optimization phases

| Phase | Theme | What it adds | Target |
|------:|-------|--------------|:---:|
| **1** | State and checkpoints | Standard `BaseChatMessageHistory` (1.1) and a move to `create_agent`/`PostgresSaver` (1.2): resumable checkpoints and time-travel debugging. `create_checkpointer(use_postgres=False)` gives `InMemorySaver` for development; `True` gives `PostgresSaver`. | coverage 60→70% |
| **2** | Query quality | (a) Classify and rewrite queries, and skip retrieval for small talk. (b) Check answers and retrieve again if relevance < 0.6 or faithfulness < 0.7. (c) Degrade gracefully: on a RAGFlow timeout use the cache; on a connection error answer from the model alone. | coverage 75% |
| **3** | Vector cache | Qdrant (`:6333`) as a semantic result cache: 24h TTL, invalidation tied to versions, warming and incremental sync. qdrant-client 1.17 breaks on Python 3.10, so `vector_cache_v2.py` adds an in-memory exact-match fallback. | hit rate > 60%, P50 −20% |

The proposal also outlines Phase 0 (benchmarks), Phase 4 (long-term memory through a Store,
a summary every 10 turns, user profiles and an optional multi-agent team) and Phase 5
(production).

### The planned multi-agent graph

`todo.md` §4.2 specifies a small LangGraph graph. Every node uses the same RAGFlow MCP tools
and the same [memory layers](memory-and-persistence.md):

```
Router → Ingestion → Retrieval → Writer → Verifier
```

### Planned agent modes and destructive-tool gating

These settings belong to the design and are not read by the current platform:

- `AGENT_MODE` is `openai-tools` (the default, native tool calling) or `react` (a ReAct
  loop).
- `ALLOW_DESTRUCTIVE_TOOLS=false` on the agent side, matched on the MCP server by
  `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true`. A delete tool needs both settings **and** an
  explicit `confirm` argument. `scripts/security/scan_destructive_mcp_tools.py` checks for
  this pattern.

### Planned standalone service

The proposal sketched the agent as its own service (`how_to_start.md` lines 201–229):

```bash
uvicorn api:app --host 0.0.0.0 --port 8000 --reload   # docs; the real seam uses 8009
```

- `POST /chat` is the proposal's name for what is now `POST /am/v1/agent/messages`.
- Planned ways to run it: standalone, as a mounted router (`app.mount("/agent", agent_router)`),
  or by calling `create_enhanced_agent(...)` directly.

### Planned memory and capabilities

- **Memory:** `PostgresSaver` for checkpoints, `PostgresStore` for long-term memory, and an
  `interaction_events` audit table, all in Postgres. The full model is in
  [`memory-and-persistence.md`](memory-and-persistence.md).
- **Capabilities:** load RAGFlow tools with `load_mcp_tools` from RAGFlow MCP (`:9382`). The
  shipped agent instead searches with `repo.search_corpus` and the workspace's own token.
- **Model:** OpenRouter (`anthropic/claude-sonnet-4-5`).
- **Skill contract:** accepts `{tenant_id,user_id,thread_id,task_type,inputs,ragflow.dataset_scope,
  output_policy}` and returns `{status,thread_id,answer_markdown,citations[],artifacts[]}`.

### Open questions

- Two roadmaps disagree about status; see [`overview.md`](overview.md). `todo.md` shows
  Phase 2 not started and Phase 1 blocked by the RAGFlow embedding-bind error. That error was
  resolved on 2026-09-27 by registering a default embedding model
  ([RAGFlow live tests](../usage/ragflow-live-tests.md)).
- Open design questions in `todo.md`: where artifacts are stored, how much the first version
  may write, how to route by dataset scope, how MCP authenticates, how to enforce structured
  output, and how a `thread_id` links to a RAGFlow conversation.
- Postgres checkpoints need `checkpoint_schema.sql` to be run by hand.
