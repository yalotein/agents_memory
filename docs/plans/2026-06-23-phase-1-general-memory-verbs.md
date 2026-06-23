# Phase 1: General memory verbs

> Part of `docs/plans/2026-06-23-agents-memory-optimization.md`  
> Goal: generalize memory beyond investigations so any agent (Claude Code, OpenCode, OpenClaw, Hermes) can store/retrieve durable memory without knowing about `investigation_id`.  
> Approach: **TDD** — tests first, then implementation, then `gstack-review`.

## Deliverables

1. **Schema migration `0002_general_memory.sql`**:
   - New table `agents_memory.memories` (generic projection):
     ```sql
     id uuid primary key default gen_random_uuid(),
     tenant text not null,
     user_id text not null,
     namespace text not null default 'default',
     thread_id text not null,
     kind text not null check (kind in ('preference','fact','episode','decision','note')),
     content text,
     tags jsonb default '{}'::jsonb,
     event_id uuid unique not null references agents_memory.investigation_events(event_id),
     status text not null default 'active',
     content_id uuid references agents_memory.claim_content(id),
     created_at timestamptz not null default now(),
     updated_at timestamptz not null default now()
     ```
   - Indexes: `(tenant, user_id, namespace, thread_id)`, `(tenant, user_id, kind)`, `(event_id)`.
2. **Generalize `Scope`** (`extensions/memory/repo.py`):
   - Change `Scope` from `(tenant, user_id, investigation_id)` to `(tenant, user_id, namespace, thread_id)`.
   - Add `investigation_id` property that returns `thread_id` when `namespace == 'investigation'`.
   - UUID validation only when `namespace == 'investigation'`.
   - Keep all existing investigation-verb methods working unchanged by using the `investigation_id` property.
3. **New `MemoryRepo` methods**:
   - `record_memory(scope, content, kind='note', tags=None, status='active', idempotency_key=None)`
   - `recall_memories(scope, query=None, kind=None, limit=10)`
   - `forget_memory(scope, memory_id)` — soft-delete via `status='forgotten'` + content redaction through existing `claim_content` pattern
   - `list_memories(scope)` — list namespaces/threads for the tenant/user
4. **New MCP tools** registered after the 7 investigation verbs:
   - `remember(text, kind?='note', namespace?='default', tags?)`
   - `recall(query, namespace?='default', top_k?)`
   - `forget(memory_id)`
   - `recall_latest()`
   - `list_my_memory()`
5. **Tests**:
   - `tests/extensions/test_memory_general.py`: hermetic tests for `Scope` generalization, `record_memory`, `recall_memories`, `forget_memory`, cross-tenant isolation, namespace isolation, investigation UUID validation.
   - Update existing tests if any rely on the old `Scope` constructor shape.
6. **gstack `/review`** before merging.

## TDD order

1. Write migration `0002_general_memory.sql` first.
2. Write tests for `Scope` generalization and new repo methods (they will fail until repo changes).
3. Generalize `Scope` and add repo methods.
4. Write tests for new MCP tools (they will fail until tools exist).
5. Add MCP tools.
6. Run `ruff check .`, `pytest`, CI memory gates.
7. Commit, push, gstack review.
8. Merge only after approval.

## Exit criteria

- A non-patent agent can store "always use pytest" via `remember` with **no investigation_id**.
- `recall` returns the stored memory scoped to `(tenant, user, namespace)`.
- Cross-tenant reads still collapse to NOT_FOUND.
- Existing investigation-verb tests still pass unchanged.
- Review completed and branch merged.
