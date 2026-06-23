# Phase 0: RAGFlow index skeleton + live integration test

> Part of `docs/plans/2026-06-23-agents-memory-optimization.md`  
> Goal: build the thin `RagflowIndex` client that will later back `search_memory` and the write-through index.  
> Approach: **TDD** — tests first, then implementation, then `gstack-review`.

## Deliverables

1. `extensions/memory/ragflow_index.py` — `RagflowIndex` class:
   - `from_env()` returns no-op when `RAGFLOW_API_KEY` is unset.
   - `ensure_dataset(tenant)` idempotently creates/returns a RAGFlow dataset named `agent-memory::{tenant}`.
   - `upsert_memory(...)` creates a doc + chunk with memory text + `meta_fields`.
   - `search(tenant, question, top_k, threshold, metadata_condition=None)` — **tenant required positional**, structurally merges `wedge_tenant=tenant` filter.
   - `delete_memory(tenant, event_id)` removes the embedded copy.
   - `rebuild_from_events(repo, tenant)` — deferred; stub with `NotImplementedError`.
   - All methods are "never-raising": log and swallow errors, returning honest empty/degraded results.
2. `tests/extensions/test_ragflow_index.py` — unit tests for no-op path + malformed-env path.
3. `tests/extensions/test_ragflow_index_live.py` — live integration test (skipped unless `RAGFLOW_API_KEY` and a reachable RAGFlow are present):
   - idempotent `ensure_dataset`
   - `upsert_memory` → `search` returns the memory for the right tenant, not for another tenant
   - `delete_memory` removes it from search
4. Update `extensions/memory/repo.py` constructor to accept optional `index: RagflowIndex | None = None` (default `None`).
5. gstack `/review` on the PR/branch before merging to `new-update`.

## TDD order

1. Write `test_ragflow_index.py` first (no-op + env-resolution).
2. Write `ragflow_index.py` skeleton to make those pass.
3. Write `test_ragflow_index_live.py` with `@pytest.mark.ragflow`.
4. Implement live methods to make live tests pass when RAGFlow is up.
5. Run `ruff check .` and `pytest` locally.
6. Commit, push, run `gstack-review`.
7. Merge only after review approval.

## Exit criteria

- `from_env()` with no key returns a no-op instance; all existing tests green.
- Live tests pass when `RAGFLOW_API_KEY` is set and RAGFlow is reachable; skip cleanly otherwise.
- Cross-tenant isolation test: tenant A's `search` never returns tenant B's memory.
- Review completed and branch merged.
