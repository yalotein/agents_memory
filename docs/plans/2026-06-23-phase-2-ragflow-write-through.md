# Phase 2: RAGFlow-backed memory search + write-through

> Part of `docs/plans/2026-06-23-agents-memory-optimization.md`  
> Goal: make RAGFlow the derived semantic index for memory text, and expose `search_memory` while keeping `search_corpus` as a RAGFlow artifact proxy.  
> Approach: focused TDD slices, review, merge.

## Deliverables

1. **Write-through from repo methods to `RagflowIndex`**:
   - `record_memory` → `index.upsert_memory(...)` after Postgres commit.
   - `record_finding` → `index.upsert_memory(...)` after Postgres commit.
   - `record_ruled_out` → `index.upsert_memory(...)` after Postgres commit.
   - `record_claim_provenance` → `index.upsert_memory(...)` after Postgres commit (claim only, no quote).
   - All writes are best-effort, background-thread, swallow-and-log. RAGFlow down must not fail the authoritative write.

2. **`build_server()` wires `RagflowIndex.from_env()` into `MemoryRepo`**:
   - If `RAGFLOW_API_KEY` is unset, `from_env()` returns no-op; existing behavior unchanged.

3. **New MCP tool `search_memory`**:
   - Calls `index.search(tenant, question, top_k, threshold)`.
   - Returns honest `{degraded: true, results: []}` when index is no-op or RAGFlow unreachable.
   - Tenant filter is structurally enforced by `RagflowIndex.search()`.

4. **Keep `search_corpus` as a thin proxy to RAGFlow's own MCP**:
   - Replace the current mock with a real call to `ragflow/mcp/server/server.py` on port 9382 (or `POST /api/v1/retrieval` if MCP is awkward).
   - Returns `"source": "ragflow_corpus"` hits.
   - Falls back to the mock only if `RAGFLOW_API_KEY` is unset, so existing tests keep passing.

5. **Tests**:
   - `test_ragflow_write_through.py`: two tenants' memories never cross-retrieve; RAGFlow down → writes still succeed.
   - `test_search_memory.py`: `search_memory` returns degraded when no key; returns results when configured (live, marked `@pytest.mark.ragflow`).
   - Update `test_server.py` tool ordering: `search_memory` and `search_corpus` are both retrieval verbs and must come after memory verbs.

## TDD order

1. Write tests for write-through and `search_memory` (they will skip/fail until implementation).
2. Wire `RagflowIndex` into `MemoryRepo` and `build_server()`.
3. Add background write-through calls in repo methods.
4. Add `search_memory` tool and update `search_corpus` proxy.
5. Run `ruff`, `pytest extensions/memory/`, CI gates.
6. gstack review + merge.

## Exit criteria

- `record_memory` with `RAGFLOW_API_KEY` set projects the memory into RAGFlow within seconds.
- `search_memory` tenant A returns only tenant A's memories.
- `search_memory` with no RAGFlow config returns honest degraded envelope, no crash.
- `search_corpus` calls RAGFlow's own retrieval when configured, mock fallback otherwise.
- All tests pass; review approved; branch merged.
