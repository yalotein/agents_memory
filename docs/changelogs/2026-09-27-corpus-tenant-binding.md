# 2026-09-27 — Corpus tenant↔dataset binding (gap 3)

**Stream 2** of the umbrella plan
[`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md).
All work TDD (failing tests first). Closes gap 3 of
[`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
— **live verification: pending lead integration** (two-identity cross-tenant probe).

## Decision

Convention-based binding — no binding table, so migration `0005` was **not**
needed (it stays reserved/unused). The corpus tools reuse the wedge write-through
convention: `RagflowIndex.ensure_dataset(tenant)` resolves (and on first use
creates) the tenant's dataset as `<RAGFLOW_DATASET_PREFIX>::<tenant>`, the exact
resolution path `upsert_memory` already takes.

## What changed

- `extensions/memory/server.py`
  - New `_corpus_bound_dataset(index, identity, explicit)`: resolves the dataset
    server-side from the authenticated identity. A caller-supplied `dataset_id`
    is honored only when it matches the resolved tenant dataset; any other id
    raises the structured `MemoryError` with `code=NOT_FOUND` — the ownership-404
    envelope shape repo uses for cross-tenant reads — and is never probed against
    RAGFlow, so it leaks nothing about other tenants' datasets.
  - `_corpus_dataset_id` / `_corpus_dataset_required` (env-default resolution) are
    gone. **Breaking config change:** `RAGFLOW_CORPUS_DATASET_ID` is removed — it
    was one day old and a fixed server-wide dataset default is precisely the
    server-authority bypass this gap closes. Deployments setting it can simply
    drop the variable.
  - New degraded reason `ragflow_dataset_unavailable` for "index live but tenant
    dataset resolution degraded" (replaces `ragflow_dataset_required`). Binding
    mismatches are `NOT_FOUND`, not degraded; the unconfigured-index
    (`ragflow_not_configured`) and per-call failure envelopes are unchanged.
  - `search_corpus` now goes through the same `_corpus_gate` +
    `_corpus_bound_dataset` path as the trio (previously it trusted any
    caller-supplied `dataset_id` against the raw retrieval endpoint); its
    retrieval call, result normalization, and `ragflow_retrieval_failed` degraded
    envelope are unchanged.
  - Tool descriptions for the four corpus tools updated (the "any authenticated
    caller can ingest" honest-limit text is removed — it is no longer true).
  - `CORPUS_DATASET_ENV` removed from the module (and `__all__`).
- `extensions/memory/ragflow_index.py` — **untouched**; `ensure_dataset(tenant)`
  already implements the convention.
- Tests:
  - `extensions/memory/test_server_corpus_binding.py` (new, 18) — recording stub
    index with a tenant→dataset map over the rolled-back `api_keys` recipe:
    same-tenant id accepted; foreign/unknown id → `NOT_FOUND` with the seam never
    touched; omitted/whitespace id → resolves to the identity's tenant dataset;
    binding enforced on all four tools; no-op index and resolution-failure
    degraded envelopes on all four; retrieval failure still
    `ragflow_retrieval_failed`; bad key → `UNAUTHORIZED` before any index call;
    two-tenant isolation.
  - `extensions/memory/test_server_corpus.py` — stub gained `ensure_dataset`
    (binding seam); the four tests asserting the removed
    `RAGFLOW_CORPUS_DATASET_ID` env-default / `ragflow_dataset_required` behavior
    were deleted (behavior intentionally removed); docstring updated.

## Evidence

- `pytest -q extensions/memory`: **246 passed, 0 failed** (includes the 18 new
  binding tests, the trimmed `test_server_corpus.py`, and other streams'
  in-flight tests).
- `pytest -q tests/extensions`: 22 passed, 3 skipped (env-gated live classes).
- `.venv/bin/ruff check extensions/memory`: clean.

## Docs synced in this change

- [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
  — gap 3 marked RESOLVED with evidence and a one-line forward note on a future
  team-shared second dataset (status header left for the lead).
- [`../usage/corpus-file-ingest.md`](../usage/corpus-file-ingest.md) — env table
  (`RAGFLOW_CORPUS_DATASET_ID` removed, `RAGFLOW_DATASET_PREFIX` documented),
  "Authorization honesty" replaced by the binding rule, degraded table, live-run
  procedure (incl. the cross-tenant probe step).
- Forward design remains recorded in
  [`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md)
  (not built here).

## Deliberately deferred

- Live two-identity cross-tenant run — the lead's integration step.
- Team-shared dataset — a future *second* bound dataset per identity (forward
  note in the gap-3 resolution only; no schema or code).
