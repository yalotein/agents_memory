# Memory and persistence

This page explains how agents-memory stores agent memory, and where each kind of data lives.
Read it before you change the memory store, its schema or how memory is searched.

The page has two parts:

1. **The memory and provenance service**, which ships today. It lives in
   `agents_memory/memory/` and is what "agents-memory owns memory" means now.
2. **The orchestrator-owned four layers**, a design for a future LangGraph orchestrator.
   That orchestrator is design-only in this checkout ([`orchestrator.md`](orchestrator.md)).
   The design's source is `ragflow/memory.md`.

Both use Postgres (any Postgres 15+; see [`../usage/accounts.md`](../usage/accounts.md)).

## The memory and provenance service

The memory service is a standalone memory product that AI agents use alongside RAGFlow. An
agent drives it through MCP, and the same verbs are available from the `am` CLI and the HTTP
API. It came out of the
[memory-first design](../plans/2026-06-22-memory-first-flip-design.md).

| Piece | Where |
|-------|-------|
| MCP server (memory tools first, then document search) | `agents_memory/memory/server.py` |
| Postgres store (the memory tables plus an append-only audit log of events) | `agents_memory/memory/repo.py`, `migrations/0001_initial.sql` |
| Recall **compression** (`select_salient` plus an optional LLM narrative) | `agents_memory/memory/recall.py` |
| Access-key auth (`sk_am_`, hashed, constant-time compare) | `agents_memory/auth/apikey.py` |

All four are implemented and tested; [component status](component-status.md) has the details.

### How memory is stored

Every change appends one row to `investigation_events` and, in the *same transaction*,
writes the readable tables: `findings`, `ruled_out`, `sources` and `claim_provenance`.

The event log is an append-only **audit trail**: it records who did what and when, with a
payload that holds **structure only**, never raw quote text or other personal data. A
`memory_recorded` event written before the change described below is the one exception: it holds
its note's tags, and the log is never rewritten. Because the payload leaves the content out,
the tables cannot be rebuilt from the log, and there is no replay tool. The tables hold the
memory, so **back them up together with the log**: the whole `agents_memory` schema in one dump
([backup and restore](../usage/operations.md#backup-and-restore)).

Raw quote text lives **only** in the `claim_content` table, which `claim_provenance.content_id`
points to. That table can be redacted. So **forget means redact or delete the content row and
leave a tombstone**, and the immutable log keeps the structure without the personal data.

The `redact_quote` MCP tool redacts a citation's `claim_content` row through its
`provenance_id`: it clears the content and keeps the structural link. General `remember` notes
are redacted with `forget`: it clears the note's content and tags, and its `claim_content`
row. A note's tags never enter the event log either, so a note forgotten since that change
leaves no text of its own behind. A note forgotten before it keeps its tags and its stored text
until a one-off maintenance statement has run, and no run of it is recorded here; the
statements are in
[Notes forgotten before the clear](../issues/2026-11-27-notes-forgotten-before-the-clear.md).

### Who can see what

agents-memory is its own authenticator: it has native accounts and access keys, and no
external identity provider.

- An `sk_am_` access key maps to an `Identity` of `(tenant, user)`. For a personal key the
  tenant is the user's own id.
- An **investigation** (`investigation_id`) is a piece of work that spans several sessions.
  It is a separate dimension from `thread_id`.
- Every repository read and write is scoped by `Scope(tenant, user, investigation_id)`. A read
  across tenants or users answers `NOT_FOUND`, so a caller cannot even tell whether someone
  else's record exists.

Two layers enforce this. The repository adds the scope to every query, and since 0.3.0
Postgres row-level security backs it for the application role (see
[Isolation enforcement](team-shared-memory.md#isolation-enforcement)). Isolation is a hard,
CI-gated rule.

### Teams

A team is one more tenant. Its id is `team_<uuid4 hex>` (a row in `teams`), and a member's
writes keep `user_id` = the member. Keys record `tenant_origin`: `'provisioned'` for personal
keys and `'team'` for keys pinned to a team.

- A SQL trigger (migration `0005_team_shared_memory.sql`) makes it impossible to store a team
  key without a `memberships` row.
- `KeyResolver.resolve` re-checks membership **on every request**, so a removed member is
  refused on their next call.
- `Scope.shared` marks a team scope. Its event-group id is a uuid5 of
  `tenant:namespace:thread_id` (without `user_id`), so one team thread is one group.
- Reads drop the `user_id` filter through one helper, `_read_filter`, so a team read returns
  every member's rows. Forget and redact stay author-only, and team owners get an audited
  override.
- Pinned keys work on the memory and document tools, `/am/v1/agent/messages` and
  `/am/v1/a2a/*`. Management routes (`/am/v1/keys*`, `/am/v1/teams*`, `/am/v1/invites*`) answer
  403 `PINNED_KEY_NOT_ALLOWED`.

The full model, including how to pick a workspace with `workspace_id`, is in
[Team shared memory](team-shared-memory.md).

### Where memory and documents live in RAGFlow

Each workspace has its own RAGFlow tenant for documents. A workspace is bound to each of its
RAGFlow datasets **by id** in `agents_memory.scope_datasets` (primary key
`(scope_id, purpose)`, `dataset_id` unique, the first writer wins). Renaming a dataset in
RAGFlow never moves the binding, and resolution never looks a dataset up by name. An index
with no binding store attached fails closed.

**Memory and documents are kept apart.** Each memory is also copied, as `<event_id>.txt`, into
a hidden memory dataset per workspace, so it can be searched by meaning. That dataset is bound
as `(<scope>, 'memory')` and named `agent-memory::<scope>::memory`; nothing reads the name back.

- The gateway never pins the memory dataset, and `list_workspaces` never returns it.
- `search_memory` reads only that dataset, and returns `[]` without calling RAGFlow when the
  dataset does not exist.
- Every copy is owed through the `index_outbox` table (migration 0021), written in the same
  transaction as the memory. The writing process tries the copy first and deletes the row
  once RAGFlow confirms it; a failed, dropped or lost copy stays and
  [`index_outbox`](../../agents_memory/memory/index_outbox.py) `drain` retries it with backoff
  (the compose `index-outbox` ops service). `rebuild --workspace <id>` copies a whole
  workspace again. Forgotten memories and redacted claims are never copied again.
- `delete_memory` purges the copy from the memory dataset and from the documents dataset,
  where copies lived before 0.1.3. Only RAGFlow's "not found" answer counts as already
  deleted; any other error is a failed delete, so retention keeps the row and retries. The one-shot
  [`move_projections`](../../agents_memory/memory/move_projections.py) moves those older copies
  ([upgrade notes](../usage/upgrading-to-0.1.3-and-0.2-rc.md#upgrading-to-013)).

Document search and listing never create a dataset. A `dataset_id` from another workspace
answers `NOT_FOUND`.

### Database layout

Everything lives in the Postgres **`agents_memory`** schema, never `public`. There are two
main roles:

- **`am_migrate`** owns the schema and runs migrations (DDL).
- **`am_app`** is the runtime role (DML only, `search_path=agents_memory`). The server connects
  as `am_app` through `AGENTS_MEMORY_DSN`.

Maintenance jobs that must cross tenants use a third role, `am_maint`; see the
[row-level security runbook](../usage/row-level-security.md#maintenance-role).

### Recall returns a summary, not a timeline

`recall_investigation` returns a four-part envelope: `{what_matters_now, decided, still_open,
why}` (see [`recall.py`](../../agents_memory/memory/recall.py)).

- A `still_open` line is its summary alone. Why it is open is a code beside the summary, never an
  English sentence on the line: with `with_items=true`, `items` repeats the first three parts as
  codes (agents leave it off, so their recall is not twice the size; the Workbench and
  agents_debate ask), so each client words them in its reader's language:
  `what_matters_now: [{summary, tags}]` (`contested`, `risk_high`, `risk_critical`),
  `decided: [{summary, kind}]` (`finding`, or `ruled_out` with `reason`),
  `still_open: [{summary, gap}]` (`no_provenance` or `weak_evidence`) and `overflow`.
  `budget_chars` packs `items` first: a client that asks for the codes keeps them, and the
  lines, which say the same things again, wait for what is left. The English string lists stay
  for one release.
- With `narrative=false`, recall skips the model even when one is configured and words the
  envelope deterministically (agents_debate sends it to stay inside its recall budget).

- `why` carries **real citations**: source, quote and stance.
- Each provenance claim attaches to its **single best-matching finding**, so near-duplicate
  findings do not collect the same quotes twice or get marked `contested` too often. The
  match is made on the label both rows carry first: agents_debate writes a claim's label into
  the `detail` of the finding that is the claim (`kind: claim`) and, with each citation, into
  that citation's source metadata. The citation keeps its label on its own provenance row
  (`claim_provenance.source_label`, migration 0026). The `sources` row is one per document and
  holds only the newest citation's metadata, so it cannot say which claim a citation belongs
  to: read from there, one document cited for two claims moved the first claim's citations to
  the second. A citation recorded before 0026 has its label only where its source has that one
  citation; every other citation without a label falls back to text overlap.

**Try it:** [`RUNBOOK_ANALYST_DOGFOOD.md`](../RUNBOOK_ANALYST_DOGFOOD.md) has the MCP
configuration, how the access key is passed, a one-investigation walkthrough and the recall and
provenance results to expect.

---

## Design destination: the orchestrator-owned four layers

Everything from here on is a design. None of these tables exist in this checkout; they belong
to the LangGraph orchestrator, which is not built yet.

### The principle: memory is not an artifact

- **Memory** is the agent's reasoning and continuity: conversation state, preferences, facts
  and summaries. The orchestrator owns it, and it lives in Postgres.
- **Artifacts** are business output: processed PDFs, reports, extracted JSON. RAGFlow owns them,
  and they live in RAGFlow (MinIO and MySQL) or a dedicated store. The memory event log only
  *references* them.

Keeping the two apart means agent memory does not depend on RAGFlow's internal schema, and
each can grow on its own.

### The four storage layers

| Layer | Stores | Used for | Backend (Phase 1 → Phase 2) | Partition key |
|-------|--------|----------|------------------------------|---------------|
| **Short-term state** (Checkpointer) | workflow checkpoints, intermediate state | resume / replay / recover a thread | `InMemorySaver` → `PostgresSaver` | `thread_id` |
| **Long-term memory** (Store) | user facts / preferences / summaries (searchable text) | cross-thread personalization | `InMemoryStore` → `PostgresStore` | `namespace` (incl. `tenant_id`+`user_id`) |
| **Interaction history** (Event log) | append-only user/agent/tool events | audit, analytics, debugging, replay | custom Postgres table `interaction_events` | `(tenant_id,user_id,thread_id,created_at)` |
| **Artifacts** | PDFs, reports, extracted JSON, citations | reuse / download outputs | RAGFlow dataset (MinIO+MySQL) or blob store | `artifacts/<tenant_id>/<user_id>` |

**Phase 1 and Phase 2.** Phase 1 (development) uses the in-memory backends. They are fast and
need no database, but they are lost on restart and work in one process only. Phase 2
(production) swaps in the Postgres-backed versions and adds the event log. That switch is only
a backend swap if the same `thread_id` and `namespace` rules are used from day one.

### Identity model

Three identifiers scope everything (see also [`overview.md`](overview.md)):

- **`tenant_id`**: the organization scope (optional for a single tenant).
- **`user_id`**: the native account id (`agents_memory.accounts.user_id`).
- **`thread_id`**: deterministic, `"<product>:<tenant_id>:<user_id>:<session_or_task_id>"`, for
  example `claudecode:acme:user_42:chat_20260128_001`. A RAGFlow conversation maps as
  `ragflow:{tenant_id}:{user_id}:{ragflow_conversation_id}`.

Recommended store namespaces:

```python
("memories", tenant_id, user_id, "facts")
("memories", tenant_id, user_id, "preferences")
("memories", tenant_id, user_id, "summaries")
```

### Schemas

**Managed by LangGraph** (created automatically by `PostgresSaver`/`PostgresStore`):
`checkpoints`, `checkpoint_writes` and `store`. The checkpoint tables need the orchestrator's
`checkpoint_schema.sql` to be run once.

**Custom audit table** (from `memory.md`):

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

**No app-level tables exist for this design.** An older reference schema,
`scripts/init-db.sql` (`agent_requests`, `session_history` with role and content turns,
`agent_metrics`, `agent_heartbeats`, and `document_vectors` with a pgvector `vector(1536)` and
an ivfflat cosine index), was deleted on 2026-10-03 because no code used it. See
[`../issues/2026-09-29-orphan-sql-artifacts.md`](../issues/2026-09-29-orphan-sql-artifacts.md);
its closing note also tracks the data-layer review's finding about divergent DDL strategies,
which has no issue of its own. The checkpointer, store and `interaction_events` DDL is **not**
in this checkout; it belongs to the orchestrator.

### End-to-end data flow: "summarize a PDF and save the output"

1. The user asks in a Claude Code chat.
2. The skill builds `{tenant_id, user_id, thread_id, task_type, inputs, output_policy}` and
   calls the orchestrator.
3. The orchestrator loads the checkpointer state for `thread_id` and the store memories for
   `(tenant_id,user_id)`.
4. It runs the multi-agent graph, and calls RAGFlow through MCP when it needs retrieval or
   parsing.
5. It writes back: checkpoints after key steps, `interaction_events` for every message, tool
   call and error, store updates for anything the user asked to "remember", and the artifact
   (the processed PDF) to a RAGFlow dataset.
6. It returns `{answer_markdown, citations[], artifacts[]}`.

### Security and multi-tenancy

- Treat DSNs, access keys and session tokens as secrets, and never log them.
- Enforce isolation by including `tenant_id` and `user_id` in every namespace and event row.
- Use Postgres **RLS** if database access is exposed beyond the orchestrator service.

## What exists today

- **The memory and provenance service is real** (`agents_memory/memory/`,
  `agents_memory/auth/apikey.py`): durable, audited, scoped and CI-gated. See
  [The memory and provenance service](#the-memory-and-provenance-service) above.
- **Team shared memory is real.** Teams, memberships, pinned keys, per-request membership
  checks, shared reads with author-only forget and redact plus an audited owner override, and
  per-workspace documents. See [Teams](#teams) and [Team shared memory](team-shared-memory.md).
- **The orchestrator-owned four layers are design-only.** The checkpointer, store and
  `interaction_events` tables do not exist in this checkout; they belong to the LangGraph
  orchestrator, which is absent.
- The A2A demo agents keep **in-process** memory only (a per-session dict holding the last 5
  turns), which illustrates Phase 1-style memory that is lost on restart. See
  [`multi-agent-a2a.md`](multi-agent-a2a.md).
