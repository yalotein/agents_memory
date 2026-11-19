# Memory & Persistence

> The conceptual heart of the project. Source: `ragflow/memory.md` (authoritative). The orchestrator
> that *uses* these layers is 📐 design-only here ([`orchestrator.md`](orchestrator.md)); the Postgres
> that *hosts* them is ✅ present ([`supabase-stack.md`](supabase-stack.md)).
>
> **What is REAL today** is *not* the orchestrator-owned four-layer memory below — it is the
> **memory + provenance wedge** (Approach C), described first. The four layers below remain the
> design destination for when the orchestrator is built.

## The memory + provenance wedge (REAL)

This is the shipped, pilot-ready core (commits `04f77ee` + `aff395b` + the citation-attachment fix).
It is the standalone memory product from the
[memory-first flip design](../plans/2026-06-22-memory-first-flip-design.md): a local **MCP server**
the analyst drives through their AI client, *alongside* RAGFlow — not the orchestrator.

| Piece | Status | Where |
|-------|:------:|-------|
| MCP server (memory verbs first; `search_corpus` degraded-honest last) | ✅ | `extensions/memory/server.py` |
| Event-sourced store (append-only log + projections) | ✅ | `extensions/memory/repo.py`, `migrations/0001_initial.sql` |
| Recall **compression** (`select_salient` + optional LLM narrative) | ✅ | `extensions/memory/recall.py` |
| Shared API-key auth (`sk_am_`, hashed, constant-time) | ✅ | `extensions/auth/apikey.py` |

**Storage model — event sourcing.** Every mutation appends one row to `investigation_events` (the
source of truth: who/when/verb + a **structure-only** payload, never raw quote text/PII) and, in the
*same transaction*, writes the projection row(s): `findings`, `ruled_out`, `sources`,
`claim_provenance`. Raw quote text lives **only** in the redactable `claim_content` table referenced
by `claim_provenance.content_id` — so **forget = redact/delete the content row + tombstone**, and the
immutable log truthfully retains structure without the PII. Since 2026-09-27 this promise holds for
citations too: the `redact_quote` MCP tool redacts a `claim_content` row via its `provenance_id`
(NULLs the content, keeps the structural link); general `remember` notes are redacted via `forget`.

**Identity & scoping.** `am` is the authenticator (not Supabase GoTrue). An `sk_am_` API key maps to
a `(tenant, user)` `Identity`; the third dimension is **`investigation_id`** (a multi-session
investigation, a new top-level dimension orthogonal to `thread_id`). Every repo read/write is scoped
by `Scope(tenant, user, investigation_id)` — a cross-tenant or cross-user read collapses to
`NOT_FOUND`. This is enforced by a repository layer (not RLS) for the pilot, with the isolation as a
**hard, CI-gated** invariant.

**Team identity (2026-09-28, M1–M3 of [`team-shared-memory.md`](team-shared-memory.md)).** Keys
carry `tenant_origin ∈ {'provisioned' (personal), 'team'}`. A *team key* has
`tenant = team_<uuid4 hex>` (a `teams` row) and `user_id = member sub`; a SQL trigger (migration
`0005_team_shared_memory.sql`) makes shared-scope keys unmintable without a `memberships` row, and
`KeyResolver.resolve` re-checks membership **per request** — a removed member collapses to
NOT_FOUND on the next call. `Scope.shared` marks team scopes; the event-group id is uuid5-derived
per team scope (`tenant:namespace:thread_id`, dropping `user_id`, so one team thread is one group),
and repo reads relax the `user_id` conjunct through one `_read_filter` helper, so team reads return
the union of members' rows while write/privacy gates stay author-only (team owners get an audited
override). The team corpus is the same per-tenant dataset machinery with the team as tenant.
Since rescue P3-2 (migration 0012) each workspace is bound to its RAGFlow dataset **by id** in
`agents_memory.scope_datasets` (`(scope_id, purpose)` primary key, `dataset_id` unique, first
writer wins), so renaming the dataset in RAGFlow never moves the binding. The name
`agent-memory::<scope>` is read once, as a legacy backfill for a scope that predates 0012; a
name whose dataset is already bound to another scope (squatted) is never reused, and a fresh
dataset is created instead. An index with no binding store attached fails closed. Since rescue
P3-3, **Memory ≠ Artifact is enforced**: memory projections (`<event_id>.txt`) live in a hidden
per-workspace dataset bound as `(<scope>, 'memory')` and named `agent-memory::<scope>::memory`
(nothing reads that name back; there is no legacy lookup for it). The gateway never pins it and
`list_workspaces` never returns it. `search` reads only that dataset and returns `[]` without a
call when it does not exist; `delete_memory` purges the memory dataset and the documents dataset
(where projections lived before 0.1.3). The one-shot
[`move_projections`](../../extensions/memory/move_projections.py) moves the legacy copies
([`operations.md`](../usage/operations.md#upgrading-to-013)). Corpus
search and listing never create a dataset; foreign `dataset_id` → NOT_FOUND. Team keys are wedge/CLI-only credentials — the HTTP front door rejects shared-scope
identities (403) in v1.

**Schema layout.** Everything lives in the Supabase Postgres **`agents_memory`** schema, never
`public`. Two roles: **`am_migrate`** (DDL only) provisions the schema; **`am_app`** (DML only,
`search_path=agents_memory`) is the runtime role the server holds via `AGENTS_MEMORY_DSN`.

**Recall returns compression, not a timeline.** `recall_investigation` returns the four-axis
envelope `{what_matters_now, decided, still_open, why}` — see
[`recall.py`](../../extensions/memory/recall.py). `why` carries **real citations** (source + quote +
stance), and each provenance claim attaches to its **single best-matching finding** so near-duplicate
findings don't over-attach quotes or over-tag `contested`.

**Run it:** see [`RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md) for the exact MCP config,
`api_key` usage, a one-investigation flow, and the expected recall/provenance checks.

---

## (Design destination) The orchestrator-owned four layers

## The principle: Memory ≠ Artifact

- **Memory** = agent reasoning & continuity (conversation state, preferences, facts, summaries).
  Owned by the orchestrator; lives in Postgres/Supabase.
- **Artifact** = business output (processed PDFs, reports, extracted JSON). Owned by RAGFlow; lives
  in RAGFlow (MinIO+MySQL) or a dedicated store, *referenced* from the memory event log.

This separation keeps agent memory decoupled from RAGFlow's internal schema and lets each scale on
its own.

## The four storage layers

| Layer | Stores | Used for | Backend (Phase 1 → Phase 2) | Partition key |
|-------|--------|----------|------------------------------|---------------|
| **Short-term state** (Checkpointer) | workflow checkpoints, intermediate state | resume / replay / recover a thread | `InMemorySaver` → `PostgresSaver` | `thread_id` |
| **Long-term memory** (Store) | user facts / preferences / summaries (searchable text) | cross-thread personalization | `InMemoryStore` → `PostgresStore` | `namespace` (incl. `tenant_id`+`user_id`) |
| **Interaction history** (Event log) | append-only user/agent/tool events | audit, analytics, debugging, replay | custom Supabase table `interaction_events` | `(tenant_id,user_id,thread_id,created_at)` |
| **Artifacts** | PDFs, reports, extracted JSON, citations | reuse / download outputs | RAGFlow dataset (MinIO+MySQL) or blob store | `artifacts/<tenant_id>/<user_id>` |

> **Phase 1 vs Phase 2.** Phase 1 (development) uses the in-memory backends — fast, no DB, but lost
> on restart and single-process. Phase 2 (production) swaps in the Postgres-backed versions and adds
> the event log. The migration is a backend swap *only if* you keep the same `thread_id` and
> `namespace` rules from day one.

## Identity model

Three identifiers scope everything (see also [`overview.md`](overview.md)):

- **`tenant_id`** — org scope (optional single-tenant).
- **`user_id`** — the **GoTrue JWT `sub`**. Provisioning keeps the RAGFlow user id equal to `sub`
  (see [`supabase-stack.md`](supabase-stack.md)).
- **`thread_id`** — deterministic: `"<product>:<tenant_id>:<user_id>:<session_or_task_id>"`, e.g.
  `claudecode:acme:user_42:chat_20260128_001`. A RAGFlow conversation maps as a distinct case:
  `ragflow:{tenant_id}:{user_id}:{ragflow_conversation_id}`.

Recommended store namespaces:
```python
("memories", tenant_id, user_id, "facts")
("memories", tenant_id, user_id, "preferences")
("memories", tenant_id, user_id, "summaries")
```

## Schemas

**LangGraph-managed (auto-created by `PostgresSaver`/`PostgresStore`):** `checkpoints`,
`checkpoint_writes`, `store`. (Checkpoint tables require running the orchestrator's
`checkpoint_schema.sql` once.)

**Custom audit table** (`memory.md`):
```sql
CREATE TABLE IF NOT EXISTS interaction_events (
  id BIGSERIAL PRIMARY KEY,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, thread_id TEXT NOT NULL,
  role TEXT NOT NULL,           -- user | assistant | tool | system
  event_type TEXT NOT NULL,     -- message | tool_call | tool_result | error | checkpoint | artifact
  content_text TEXT, content_json JSONB,
  tool_name TEXT, tool_args JSONB, tool_latency_ms INTEGER,
  status TEXT, error_code TEXT, error_message TEXT,
  artifact_ref JSONB            -- {provider, id, ragflow_dataset_id, ragflow_document_id, ...}
);
CREATE INDEX IF NOT EXISTS idx_events_user_thread_time
  ON interaction_events (tenant_id, user_id, thread_id, created_at DESC);
```

**App-level analogues — none live.** The former `scripts/init-db.sql` reference schema
(`agent_requests`, `session_history` (role/content turns), `agent_metrics`,
`agent_heartbeats`, `document_vectors` with pgvector `vector(1536)`, ivfflat cosine) was
deleted 2026-10-03 as an orphan artifact: no code reads or writes those tables. See
[`../issues/2026-09-29-orphan-sql-artifacts.md`](../issues/2026-09-29-orphan-sql-artifacts.md)
— its closeout note also tracks data-layer review finding **F3** (divergent DDL
strategies), which has no dedicated issue. The checkpointer/store/`interaction_events` DDL
is **not** in this checkout — it belongs to the orchestrator subsystem.

## End-to-end data flow ("summarize PDF and save output")

1. User asks in a Claude Code chat.
2. The skill builds `{tenant_id, user_id, thread_id, task_type, inputs, output_policy}` and calls the
   orchestrator.
3. Orchestrator loads checkpointer state for `thread_id` and store memories for `(tenant_id,user_id)`.
4. Runs the multi-agent graph; calls RAGFlow via MCP when it needs retrieval/parse.
5. Writes back: checkpoints after key steps, `interaction_events` for every message/tool/error,
   store updates for anything the user asked to "remember", and the artifact (processed PDF) to a
   RAGFlow dataset.
6. Returns `{answer_markdown, citations[], artifacts[]}`.

## Security / multi-tenancy

- Treat `SUPABASE_DB_URI` and JWT secrets as secrets; never log them.
- Enforce isolation by including `tenant_id`+`user_id` in every namespace and event row.
- Use Supabase **RLS** if DB access is exposed beyond the orchestrator service.

## Current reality

- **The memory + provenance wedge is real** (`extensions/memory/`, `extensions/auth/apikey.py`) —
  durable, event-sourced, scoped, CI-gated, with a passing live stdio smoke. See the
  [wedge section](#the-memory--provenance-wedge-real) above. This is what "agents_memory owns memory"
  means *today*.
- **Team shared memory is real (2026-09-28, M1–M3)** — the wedge's identity model now spans teams:
  `teams`/`memberships` (migration 0005), team keys with a per-request membership exchange,
  shared reads with author-only write gates plus audited owner override, and a per-team corpus
  dataset. M1–M3 are implemented and live-gated; the M4 CI two-key smoke is the remaining closure
  item. See the **Team identity** paragraph above and
  [`team-shared-memory.md`](team-shared-memory.md).
- The **orchestrator-owned** four layers (checkpointer/store/`interaction_events`) are still
  **design-only** — no such tables exist in this checkout, only their design and the Postgres host.
  Those belong to the (absent) LangGraph orchestrator.
- The A2A demo agents keep purely **in-process** memory (a per-session dict, last 5 turns),
  illustrating Phase-1-style ephemeral memory. See [`multi-agent-a2a.md`](multi-agent-a2a.md).
