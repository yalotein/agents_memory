<!-- /autoplan restore point: /home/frankji/.gstack/projects/yalotein-agents_memory/new-update-autoplan-restore-20260621-150159.md -->
# Backend API Plan — what `agents_memory` provides + the route surface

| | |
|---|---|
| **Date** | 2026-06-21 |
| **Owner** | Claude dynamic workflow + gstack team review (CEO / Eng / Design / DevEx) |
| **Status** | `Plan` — design artifact for build sequencing; implementation gated on the open questions |
| **Method** | Dynamic workflow: survey (4 readers) → draft → gstack-team review (4 personas applying their `plan-*-review` skills) → synthesis |
| **Related** | [auth seam](2026-06-21-auth-login-seam.md) · [single-secret-file](2026-06-21-single-secret-file.md) · [overview](../architecture/overview.md) · [orchestrator](../architecture/orchestrator.md) · [component-status](../architecture/component-status.md) |

## TL;DR

`agents_memory` is a **self-hosted, memory-aware, multi-agent RAG platform**: a stateful orchestrator
that **owns durable memory** wrapped around the vendored RAGFlow retrieval engine, behind a
multi-tenant authenticated API. Today the **authenticated front door is real** (the auth seam on
`:8009`); the **memory-owning agent body and the ingest→retrieval path are absent/blocked**. This plan
defines the full **60-route** backend surface and a **memory-first** build order that ships real value
without first reviving the whole orchestrator core.

## Status vocabulary (used throughout)

`real` = works today · `real-alias` = same handler at a 2nd path · `real-demo` = works but demo-grade
(canned, process-local, prefix-auth) · `shell` = authenticated + tenant-scoped but **no product body**
(returns `code:"agent_core_unwired"`) · `blocked` = proxiable but fails end-to-end on the embedding-bind
bug · `to-build` = absent.

**Deployable boundary (load-bearing):** three *separate* processes serve these routes —
`seam:8009` (the orchestrator front door, `app.py`), `demo-agent:8010-12` (the A2A fleet, a different
app), and `ragflow-mcp:9382` (vendored). `/health` exists on both the seam and the demo fleet with
different bodies; `/`, `/chat`, `/a2a/*` are demo-process-only. Never assume one origin serves every row.

## 1. What the app provides (capability statement)

- **[real] Multi-tenant authenticated front door** — the only fully-working seam. `create_app()`
  (`python -m extensions.custom_services.langchain_agent`, `:8009`) brokers GoTrue login/refresh and
  verifies a **fail-closed HS256 JWT** (`alg` pinned; `aud`+`exp`+`sub` enforced); every request is
  tenant-scoped server-side (`sub`→`tenant_id`); tracing/rate-limit/error-envelope/cache wired in.
- **[shell] Authenticated agent endpoint with no brain yet** — `POST /agent` authenticates + resolves
  tenant, then returns `{status:"accepted", note:"agent core not wired"}` via the `_run_agent` hook.
  Must surface `code:"agent_core_unwired"` so clients don't read the 200 as success.
- **[to-build] Memory-aware RAG answers (the headline thesis)** — message → stateful LangGraph loads
  thread state + user facts, retrieves over the tenant's datasets, reasons, returns a cited answer.
  Needs **two** independent absent prerequisites: the orchestrator brain **and** a working
  ingest→retrieval path. The **memory half can ship without the blocked RAG half.**
- **[to-build] Durable cross-session memory the orchestrator OWNS** — the real differentiator over
  bare RAGFlow: short-term continuity (LangGraph `PostgresSaver`, thread-scoped) + long-term user
  facts (`PostgresStore`, namespaced by tenant+user) in Postgres. Tables + audit log absent. **Not
  blocked by the embedding bug** → cheapest provable wedge.
- **[real] Self-hosted RAG capability layer (vendored RAGFlow), ingest→retrieval BLOCKED** — 49 MCP
  tools (25 `ragflow_*` + 24 `ragflow_web_*`) on `:9382` are individually invocable, but end-to-end
  ingest→retrieval is blocked by absent `ragflow/rag/` + `Fail to bind embedding model`.
- **[real-demo] A2A collaboration over HTTP, demo-grade** — the alpha/beta/gamma fleet (`:8010-12`,
  separate process): canned replies, process-local memory, `sk_a2a_` prefix auth (ACLs not enforced).
  The reusable `extensions/a2a/{server,registry,client,models}` package is absent. Second product axis.
- **[real] Self-hosted identity + storage backbone** — vendored Supabase (Postgres + GoTrue + Kong
  `:8000` + PostgREST + …). Note `user_provisioning` DDL needs a one-time manual run; LangGraph's stock
  tables don't get Supabase RLS, so the orchestrator must enforce tenant scoping in its query layer.
- **[real-partial] Operational hardening, single-process only** — trace-ids, rate limiting, error
  envelopes, unified cache wired; but tracing has no OTel exporter, rate-limit state is per-process,
  L3 cache is a stub. Shared store (Redis) needed before horizontal scale.
- **[real-undocumented] A working zero-to-call client toolchain** — `scripts/{gen_secrets.sh,
  secrets.sh,start_all.sh,supabase_login.py,chat_with_agent.py,setup_provisioning.py}` ARE the de-facto
  SDK/CLI (secrets → launch → login broker → REPL). Works today; undocumented; `QUICK_START.md` is stale.
- **[to-build] Auditable observability + request-entry surfaces** — append-only `interaction_events`
  log, Layer-1 Claude Code skills, and a first-party web UI are all design-only/absent.

## 2. API conventions (the reviewers' verdict: *these conventions are the real asset*)

1. **Versioning:** new product routes under `/v1` (or `/v1beta` for session/memory routes whose schema
   the absent orchestrator owns). The 5 existing unversioned routes (`/login`,`/refresh`,`/tenant`,
   `/agent`,`/health`) stay **permanent aliases via one shared handler** mounted at both prefixes —
   **not** 308 redirects (a 308 breaks POST-body clients). Vendored MCP + demo A2A paths are **not** re-versioned.
2. **Error envelope, closed `code` enum:** `{"error":{"message","status","code","trace_id"}}`. Seed
   codes: `unauthenticated, forbidden, not_found, validation_error, rate_limited, confirm_token_required,
   capability_blocked, agent_core_unwired, idempotency_conflict, upstream_error`. Clients branch on
   `code`, never string-match `message`. `to-build`/`blocked` routes return **501 + `capability_blocked`/
   `agent_core_unwired`** — never a fake 200. Stack traces never leak.
3. **Auth tiers (exactly one per route):** `public` (login/refresh/health/ready/docs/openapi/A2A
   discovery) · `user-Bearer` (Supabase HS256 JWT, fails closed, `sub`→tenant via `require_user`) ·
   `service-key` (internal observability, RAGFlow MCP transports, A2A `X-Agent-API-Key`).
4. **Identity & session-ownership:** the `tenant_id/user_id/thread_id` triple
   (`thread_id = product:tenant:user:session`) is derived **server-side** from the verified JWT, never
   trusted from the body. Before mapping `session_id`→`thread_id`, verify the session belongs to
   `(tenant,user)` else **404** (not 403 — avoids existence leak). Memory `{key}` always namespaced
   under `(tenant,user)`.
5. **Tenant isolation for orchestrator tables:** LangGraph's `checkpoints`/`checkpoint_writes`/`store`
   do **not** ship with Supabase RLS (unlike `user_provisioning`); the orchestrator must enforce
   scoping in its query layer. **Name a DRI.**
6. **Pagination + empty-state:** list endpoints use `{items:[], next_cursor, total?}`, bounded `limit`
   (default 50, max ~200), shared filters `?thread_id=&type=&since=&until=&limit=&cursor=`. Empty is
   `200 {items:[],next_cursor:null,total:0}` — never 404, never bare `[]`.
7. **Idempotency (scoped):** mutating creates (sessions, datasets, uploads, `POST /v1/agent`) accept
   `Idempotency-Key`, deduped on `(tenant,user,route,key)` within a TTL; replay returns the original (or
   409 `idempotency_conflict` if in-flight). **Pull a minimal version into Phase 1** — retrofitting is a
   rewrite (real money on model-call double-bill; double-ingest on uploads).
8. **Streaming:** `POST /v1/agent/stream` (SSE/NDJSON) emits tokens **and** structured graph events
   (tool_call, tool_result, citation, checkpoint); bridge RAGFlow's SSE. `POST /v1/agent` stays buffered.
   Design event shapes against a **real** stream, not while `/agent` is a shell.
9. **Destructive-action gating:** the engine gates the 6 RAGFlow delete tools on a per-tool **token
   value** in the tool args (`DELETE_DATASETS`/`DELETE_DOCUMENTS`/`DELETE_CHUNKS`) **plus**
   `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS`. A boolean `X-Confirm-Delete` header **cannot** satisfy it — the
   DELETE proxies must translate the client confirm into the correct token or return `confirm_token_required`.
10. **API grammar (read once, predict every route):** canonical noun is **`dataset`** (never "KB"); nest
    only for create/list under a parent (`/datasets/{id}/documents`), collapse to top-level once the id is
    known; `POST`=create, `PATCH`=partial, `PUT`=full replace. Response always carries `X-Trace-ID`;
    `429` carries `Retry-After`.
11. **Clients & docs are first-class:** the `scripts/*` toolchain is the SDK/CLI and is versioned with the
    API; a real top-level README + curl quickstart, blessed `/docs`+`/openapi.json`, and `start_all.sh`
    sourcing `secrets.sh` + a `/v1/ready` self-check are **P0**, not afterthoughts.

## 3. The backend route surface (60 routes)

### Auth & Identity
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| POST | `/login` | public | real | Broker GoTrue password login → normalized session. (tested; used by `supabase_login.py`) |
| POST | `/refresh` | public | real | Exchange refresh_token via GoTrue. |
| POST | `/v1/auth/login` | public | real-alias | Versioned alias of `/login` (same handler). |
| POST | `/v1/auth/refresh` | public | real-alias | Versioned alias of `/refresh`. |
| POST | `/v1/auth/logout` | user-Bearer | to-build | Revoke session — **net-new** GoTrue `/logout` call (no helper today). |
| GET | `/v1/auth/me` | user-Bearer | to-build | Verified caller claims (`sub,email,aud,exp`); **no** tenant upsert (unlike `/tenant`). |

### Tenant & Provisioning
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| GET | `/tenant` | user-Bearer | real | Resolve `{sub,tenant_id,email,provisioned}`. **Known issue:** GET-that-writes (upserts on every call). |
| GET | `/v1/tenant` | user-Bearer | to-build | Read-only tenant resolution; the upsert moves out. |
| POST | `/v1/tenant/provision` | user-Bearer | to-build | Idempotent provisioning (the write that pollutes `GET /tenant` today) + deep RAGFlow mapping. |
| GET | `/v1/tenant/settings` | user-Bearer | to-build | Read tenant config (default dataset, model prefs, retention). |
| PUT | `/v1/tenant/settings` | user-Bearer | to-build | Replace tenant config. |

### Agent & Chat
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| POST | `/agent` | user-Bearer | shell | Tested route (used by `chat_with_agent.py`); shell → `agent_core_unwired`. Same handler as `/v1/agent`. |
| POST | `/v1/agent` | user-Bearer | shell | Buffered turn. Phase A: checkpointer+store+LLM, retrieval stubbed. Phase B: live retrieval+citations. |
| POST | `/v1/agent/stream` | user-Bearer | to-build | Streaming turn (SSE: tokens + graph events). Design against a real stream. |
| POST | `/v1/sessions/{session_id}/cancel` | user-Bearer | to-build | Cancel in-flight run (keyed on public `session_id`). |

### Sessions & Memory  *(`/v1beta` until the PostgresSaver/Store schema is reviewed)*
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| POST | `/v1beta/sessions` | user-Bearer | to-build | Create conversation → opaque `session_id` (server maps → `thread_id`). |
| GET | `/v1beta/sessions` | user-Bearer | to-build | List caller's sessions (paginated). |
| GET | `/v1beta/sessions/{id}` | user-Bearer | to-build | Session metadata + recent turns; **404 if not owned**. |
| DELETE | `/v1beta/sessions/{id}` | user-Bearer | to-build | Forget session (checkpoints + writes); reconcile audit vs GDPR. |
| GET | `/v1beta/sessions/{id}/checkpoints` | user-Bearer | to-build | List checkpoints (resume/replay) — the 80% of time-travel. |
| GET | `/v1beta/sessions/{id}/checkpoints/{cid}` | user-Bearer | to-build | Read one checkpoint (time-travel debug). |
| POST | `/v1beta/sessions/{id}/replay` | user-Bearer | to-build | Resume/replay from a checkpoint (deferred — 20% feature). |
| GET | `/v1beta/memory/facts` | user-Bearer | to-build | Read long-term store (namespace `memories/tenant/user/{facts|preferences|summaries}`). |
| PUT | `/v1beta/memory/facts/{key}` | user-Bearer | to-build | Write/replace a fact ("remember this"); scoped under (tenant,user). |
| DELETE | `/v1beta/memory/facts/{key}` | user-Bearer | to-build | Forget a fact (data control / GDPR). |
| GET | `/v1beta/audit/events` | user-Bearer | to-build | Query append-only `interaction_events` (filtered). Depends on absent DDL. |

### Knowledge & RAG  *(proxies RAGFlow MCP; the agent only consumes `retrieve`)*
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| GET | `/v1/knowledge/datasets` | user-Bearer | to-build | List tenant datasets (`ragflow_list_datasets`). First-cut route. |
| POST | `/v1/knowledge/retrieve` | user-Bearer | **blocked** | Semantic retrieval (`ragflow_retrieval`). **The only knowledge route the agent calls.** |
| POST | `/v1/knowledge/datasets` | user-Bearer | to-build | Create dataset (`ragflow_create_dataset`). |
| GET | `/v1/knowledge/datasets/{id}` | user-Bearer | to-build | Dataset detail/config (read-only metadata; safe pre-blocker). |
| PATCH | `/v1/knowledge/datasets/{id}` | user-Bearer | to-build | Partial-update dataset config. |
| DELETE | `/v1/knowledge/datasets/{id}` | user-Bearer | to-build | Delete dataset; proxy maps confirm → token `DELETE_DATASETS`. |
| GET | `/v1/knowledge/datasets/{id}/documents` | user-Bearer | to-build | List documents (read-only metadata). |
| GET | `/v1/knowledge/documents/{id}` | user-Bearer | to-build | Document metadata/status. |
| POST | `/v1/knowledge/datasets/{id}/documents` | user-Bearer | **blocked** | Upload for ingestion; `Idempotency-Key`. Blocked on `rag/`+embedding. |
| POST | `/v1/knowledge/documents/{id}/parse` | user-Bearer | **blocked** | Parse/re-parse a document. |
| POST | `/v1/knowledge/documents/{id}/parse/stop` | user-Bearer | **blocked** | Stop a parse job. |
| GET | `/v1/knowledge/documents/{id}/chunks` | user-Bearer | to-build | List chunks (read-only). |
| POST | `/v1/knowledge/documents/{id}/chunks` | user-Bearer | **blocked** | Add a chunk (embedding path). |
| DELETE | `/v1/knowledge/chunks/{id}` | user-Bearer | to-build | Delete chunks; confirm → token `DELETE_CHUNKS`. |

### Capabilities / MCP proxy
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| GET | `/v1/capabilities` | user-Bearer | to-build | **Machine-readable liveness** `{auth:'live',agent:'not_wired',ingest:'blocked',…}` — highest-leverage honesty surface. |
| GET | `/v1/capabilities/tools` | user-Bearer | to-build | List the 49 RAGFlow MCP tools (discovery). |
| GET | `/openapi.json` | public | real | FastAPI OpenAPI schema (free from `create_app`). |
| GET | `/docs` | public | real | FastAPI Swagger UI (free today). |
| GET | `/sse` | service-key | real | RAGFlow MCP legacy SSE transport (`:9382`, vendored). |
| POST | `/messages/` | service-key | real | RAGFlow MCP SSE message-post (`:9382`, vendored). |
| POST | `/mcp` | service-key | real | RAGFlow MCP streamable-HTTP transport (`:9382`, vendored). |

### Agent-to-Agent (A2A)
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| POST | `/a2a/call` | service-key | real-demo | Demo dispatch (`:8010-12`); prefix auth, ACLs **not** enforced. |
| GET | `/a2a/agents` | public | real-demo | Demo peer registry. |
| GET | `/a2a/skills` | public | real-demo | Demo skill advertisement. |
| POST | `/chat` | public | real-demo | Demo chat (canned; demo process only). |
| GET | `/` | public | real-demo | Demo root (identity + endpoint map). |
| POST | `/v1/a2a/call` | service-key | to-build | **Production** A2A with enforced ACLs. Deferred (absent `extensions/a2a/*` package). |
| GET | `/v1/a2a/registry` | service-key | to-build | Authenticated agent/capability registry. Deferred. |

### Admin / Health / Observability
| Method | Path | Auth | Status | Purpose |
|---|---|---|---|---|
| GET | `/health` | public | real | Seam liveness (`:8009`). (Demo fleet has its own `/health` on `:8010-12`.) |
| GET | `/v1/health` | public | to-build | Versioned alias of `/health`. |
| GET | `/v1/ready` | public | to-build | Readiness: checks Supabase/RAGFlow/MCP/Postgres; `start_all.sh` polls + prints PASS/FAIL. |
| GET | `/v1/admin/rate_limit` | service-key | to-build | Rate-limit counters (replaces `/_internal/rate_limit_stats`). |
| GET | `/v1/admin/trace` | service-key | to-build | Trace/span context (replaces `/_internal/trace_info`). |
| GET | `/v1/admin/metrics` | service-key | to-build | Aggregate metrics. Deferred (no sink behind it yet). |

## 4. Build roadmap (memory-first; re-sequenced by the CEO/Eng review)

- **P0 — Honesty & DX polish on the seam that EXISTS (no orchestrator needed).** Make `/agent`+`/v1/agent`
  return `code:"agent_core_unwired"` (not a bare `accepted` 200); make `GET /tenant` read-only (move the
  upsert to a post-login hook); add `GET /v1/capabilities` liveness; bless `/docs`+`/openapi.json`;
  consolidate `/_internal/*` → `/v1/admin/*`; write the top-level README + curl quickstart; fix/retire
  `QUICK_START.md`; wire `start_all.sh`→`secrets.sh` + add `/v1/ready`; canonicalize "dataset"; publish the
  API-grammar + closed error-code enum. *Cheapest, highest-leverage; every reviewer flagged it.* **No core needed.**
- **P1 — The memory wedge: one REAL `/v1/agent` turn proving cross-session memory (retrieval MOCKED).**
  LangGraph `PostgresSaver` + `PostgresStore` + DDL with query-layer tenant scoping, wired into `/v1/agent`
  Phase A (LLM + checkpointer + store, retrieval stubbed). Ship minimal `/v1beta/sessions` + `/v1beta/memory/facts`.
  Bake in `Idempotency-Key` + session-ownership-404 from day one. **Acceptance:** log in → message → agent
  persists "my name is X" → a *new session* recalls it via the store. *The memory half is the differentiator
  and is NOT blocked by the embedding bug.* Requires core.
- **P2 — Unblock RAG, then wire retrieval (`/v1/agent` Phase B).** DRI-owned fix of the **embedding-bind
  blocker** (repair `ragflow/rag/`, point at an external embedding service, or formally descope live
  retrieval from v1). Then ship `GET /v1/knowledge/datasets` + `POST /v1/knowledge/retrieve` and wire
  retrieval + citations into the turn; flip `blocked` routes. Requires core + blocker fix.
- **P3 — Promote memory to `/v1`; add checkpoints/replay + streaming + read-only knowledge proxies.**
  Promote `/v1beta/sessions|memory`→`/v1`; add checkpoints/replay, `/v1beta/audit/events`,
  `POST /v1/agent/stream`, `/v1/sessions/{id}/cancel`, read-only dataset/document/chunk proxies,
  `GET /v1/auth/me`, `POST /v1/auth/logout`. Contracts derived from the now-real schema. Requires core.
- **P4 — Second-axis & ops surface (deferred).** Knowledge write/CRUD + ingest mgmt (with per-tool
  confirm-token mapping), PDF annotations, generic MCP tool proxy, **production A2A** (`/v1/a2a/*`, needs the
  absent package), `/v1/admin/metrics` (needs a sink), deep `/v1/tenant/provision` + settings. *Breadth, not
  the thesis — build against real usage after the heartbeat exists.*

## 5. Open questions (owner decisions — these gate the build)

1. **Embedding-bind blocker** — pick ONE + name a DRI + "done when": (a) repair `ragflow/rag/`
   task_executor+embeddings, (b) external embedding service, (c) descope live retrieval from v1. *This single
   fact gates the entire RAG half (P2); all `blocked` routes stay blocked until decided.*
2. **Audit vs forget** — `interaction_events` is append-only but `DELETE` session/fact is GDPR-forget.
   Reconcile (tombstone+redaction / retention window / separate PII column) before writing DDL.
3. **Non-RLS table scoping DRI** — who enforces tenant scoping for `checkpoints`/`checkpoint_writes`/
   `store`/`interaction_events` (RLS policies vs orchestrator query layer)?
4. **`/v1beta`→`/v1` promotion gate** for sessions/memory (proposed: DDL written+reviewed + P1 acceptance
   green). `thread_id` format, checkpoints envelope, facts namespace become one-way doors at promotion.
5. **Unwired-agent contract** — `501 + agent_core_unwired` vs `200 + wired:false`? Update the scripts in lockstep.
6. **`start_all.sh`/secrets unification** — drop hardcoded `YOUR_*` exports for `source secrets.sh` + a
   loud preflight; correct in place or delete `QUICK_START.md`?
7. **Idempotency replay semantics** — duplicate in-flight `Idempotency-Key`: return original on completion, or
   `409 idempotency_conflict` immediately?
8. **Generic MCP proxy** (`/v1/capabilities/tools/{name}`, P4) — cut, or keep scoped to read-only tools as a
   documented escape hatch?

## 6. gstack team verdicts

- **CEO — CONDITIONAL GO** on the contracts, **REJECT the original build order**: the conventions are the
  asset, but it was a 57-route cathedral on an absent load-bearing pillar with a hidden second gate
  (the blocked embedding path). Re-sequenced around the unblocked **memory wedge** with a blocker DRI + a
  first-usable-slice demo → go.
- **Eng — DONE_WITH_CONCERNS** (verified vs `app.py`/auth modules/demo/MCP): don't start route work until the
  load-bearing fixes land — the 3-deployable `layer`/origin split (the `/health` collision), `shell` status
  for `/v1/agent`, per-tool confirm-token (not a boolean header), the GET-that-writes on `/tenant`, and
  explicit session-ownership + idempotency-scope + non-RLS-table scoping rules.
- **Design — DONE_WITH_CONCERNS**: well-above-average surface; fixed the consistency/wayfinding issues — one
  canonical noun (`dataset`), one nesting rule, one ops namespace (`/v1/admin`, killing `/_internal`), a closed
  `code` enum, machine-readable `/v1/capabilities`, and `to-build`/`blocked` routes that fail loud (501) not fake 200.
- **DevEx — DONE_WITH_CONCERNS**: the contract was thoughtful but had a hole at dead center — 60 routes and not
  the one working zero-to-call path (the secrets→login→chat scripts), with the only doc describing it wrong.
  P0 makes clients first-class, fixes the doc rot, wires `start_all.sh`→`secrets.sh`, blesses `/docs`, and makes
  the unwired state honest — all shippable against today's seam.

## Execution log

- **2026-06-21** — Plan generated via dynamic workflow (10 agents, ~1.1M tokens): 4-reader survey → designer
  draft → 4 gstack persona reviews (each applying its `~/.claude/skills/gstack/plan-*-review` skill) →
  synthesis. Status: **Plan** — awaiting owner decisions on the open questions (esp. the embedding blocker)
  before P1 build. P0 (honesty/DX on the existing seam) is buildable immediately with no orchestrator core.

## Decision Audit Trail

- **Premise gate:** Owner chose **A** on 2026-06-21: continue the review assuming the plan's core premises are
  true (`auth seam real`, `agent body absent`, `RAG ingest/retrieval blocked`, memory-first wedge plausible).
- **Review scope:** Ran gstack `/autoplan` adapted to Codex. CEO, engineering, and DevEx phases apply. Design
  phase skipped because this plan has no UI surface.
- **Outside voices:** Prior logged gstack reviews were absent. Codex CLI outside voice was discarded because it
  violated the review boundary. The configured subagent tool is restricted to explicit user-delegation requests,
  so no hidden subagent verdict was used.
- **Verification:** `pytest tests/test_auth_app.py` passed (14 passed, 2 warnings), confirming the current auth
  seam before reviewing the planned contract changes.

## GSTACK REVIEW REPORT

| Phase | Status | Verdict |
|---|---:|---|
| CEO | reviewed | Conditional go: the memory wedge is the right product bet, but route breadth must stay roadmap until a real memory heartbeat exists. |
| Design | skipped | No UI/screen/component scope in this backend API plan. |
| Engineering | reviewed | P0 is buildable; P1 needs explicit contracts for idempotency, table scoping, and audit/forget before DDL or model calls. |
| DevEx | reviewed | First-run path must become honest and reproducible: capabilities, readiness, secrets preflight, quickstart, and chat client all need the same state vocabulary. |

### Highest-Priority Findings

1. **`/agent` contract migration is atomic.** Current code and tests assert `200` + `status:"accepted"` for
   the placeholder (`app.py`, `tests/test_auth_app.py`, `scripts/chat_with_agent.py`). P0's
   `501 agent_core_unwired` contract is the right honesty move, but app/tests/scripts/docs must change together.
2. **Read-only `/tenant` is a resolver/provisioner split, not a route tweak.** `GET /tenant` and `POST /agent`
   both call `tenant_for()`, and `tenant_for()` currently performs the best-effort `user_provisioning` upsert.
   Split `resolve_tenant()` from `provision_tenant()` before claiming GET is side-effect-free.
3. **Readiness and scripts disagree today.** `start_all.sh` checks for `"ok": true`, while `/health` returns
   `{"status":"ok","service":"langchain-agent"}`. `/v1/ready` should be added with a stable schema, and the
   existing `/health` poll must be corrected at the same time.
4. **P1 idempotency needs a real persistence contract.** Define uniqueness scope, replay payload, TTL, and
   duplicate in-flight behavior before the `/v1/agent` path can call an LLM or write memory.
5. **Non-RLS memory-table scoping is the top security decision.** If tables live in exposed schemas, use RLS.
   If they are private server-only tables, enforce tenant/user scoping through a repository layer with
   cross-tenant isolation tests and a named DRI.
6. **Quickstart honesty is part of the product.** Until P1 proves memory, docs should say
   "zero-to-honest-unwired-call" or equivalent, not imply real RAG answers. `docs/plans/QUICK_START.md` is stale
   on port, paths, startup behavior, and example output.

### Review Artifacts

- `docs/review/2026-06-21-backend-api-plan-review/README.md`
- `docs/review/2026-06-21-backend-api-plan-review/ceo.md`
- `docs/review/2026-06-21-backend-api-plan-review/engineering.md`
- `docs/review/2026-06-21-backend-api-plan-review/devex.md`

**UNRESOLVED DECISIONS:** embedding-blocker DRI/path; audit-vs-forget retention/redaction model; non-RLS table-scoping DRI/enforcement pattern; idempotency duplicate-in-flight semantics; whether `/agent` preserves any backwards-compatible 200 placeholder during the P0 migration.
