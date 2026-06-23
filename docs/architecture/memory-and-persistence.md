# Memory & Persistence

> The conceptual heart of the project. Source: `ragflow/memory.md` (authoritative). The orchestrator
> that *uses* these layers is 📐 design-only here ([`orchestrator.md`](orchestrator.md)); the Postgres
> that *hosts* them is ✅ present ([`supabase-stack.md`](supabase-stack.md)).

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

**App-level analogues that *are* in this repo** (`scripts/init-db.sql`, applied separately):
`agent_requests`, `session_history` (role/content turns), `agent_metrics`, `agent_heartbeats`, and
`document_vectors` (pgvector `vector(1536)`, ivfflat cosine) for RAG embeddings. The
checkpointer/store/`interaction_events` DDL is **not** in this checkout — it belongs to the
orchestrator subsystem.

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

- No checkpointer/store/`interaction_events` tables exist in this checkout — only their design and
  the Postgres host. The A2A demo agents keep purely **in-process** memory (a per-session dict, last
  5 turns), illustrating Phase-1-style ephemeral memory. See [`multi-agent-a2a.md`](multi-agent-a2a.md).
