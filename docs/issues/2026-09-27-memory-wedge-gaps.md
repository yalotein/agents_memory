# 2026-09-27 — Memory-wedge hygiene gaps (forget/index, corpus binding, recall caps)

> **Status 2026-09-27 (same day, gap-closure round): ALL FOUR GAPS RESOLVED.**
> Gap 1 — `forget` now purges the RAGFlow index via `RagflowIndex.delete_memory`,
> with an honest `index_purged`/`index_warning` envelope (live-verified:
> remember → searchable → forget → gone). Gap 2 — resolved earlier (replay
> orphan fix). Gap 3 — all four corpus tools resolve the dataset server-side
> from the authenticated identity (`ensure_dataset(tenant)`); explicit ids must
> match or get a NOT_FOUND-shaped envelope; `RAGFLOW_CORPUS_DATASET_ID` removed
> (live-verified cross-tenant rejection). Gap 4 — SQL LIMITs with 10× headroom
> and a deterministic char-budget envelope (`budget_chars`, default 6000;
> `budget` block reports limit/used/dropped/fetch). `rebuild_from_events` stays
> an explicit stub by decision — the enabling repo seam (tenant-scoped event
> reader) is recorded as a follow-up in gap 1's section. Evidence:
> [`../changelogs/2026-09-27-wedge-gap-closure-live.md`](../changelogs/2026-09-27-wedge-gap-closure-live.md)
> plus each stream's changelog; umbrella plan
> [`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md).

## What is wrong

Four verified gaps in the otherwise-real memory wedge (plus one explicit stub):

1. **`forget` never purges the RAGFlow index.** The `forget` tool
   (`extensions/memory/server.py:585-604`) calls `MemoryRepo.forget_memory`, which only
   soft-deletes in Postgres — tombstone event + `claim_content` redaction +
   `status='forgotten'` (`extensions/memory/repo.py:1190-1241`). The embedded copy written
   by `RagflowIndex.upsert_memory` (`extensions/memory/ragflow_index.py:320-418`) stays in
   the per-tenant dataset, and `RagflowIndex.delete_memory` (`ragflow_index.py:422`) —
   the purge verb — has **no caller** anywhere (grep-confirmed; the only delete in the
   module is the internal pre-upsert cleanup at `:385`). Forgotten PII remains
   retrievable through `search_corpus`.
   **RESOLVED 2026-09-27 (stream 1).** The `forget` tool now purges the index copy
   via `RagflowIndex.delete_memory(tenant, event_id)` and reports the outcome honestly:
   `index_purged: true` on success; `index_purged: false` + an `index_warning` reason
   (`ragflow_not_configured` / `ragflow_delete_failed` / `index_purge_skipped`) when the
   index is unconfigured, the delete fails, or the record `event_id` cannot be resolved —
   never a silent all-good. Postgres stays the source of truth: the forget itself
   succeeds regardless. One seam caveat: `forget_memory`'s envelope carries only
   `(memory_id, status)`, so the tool resolves the record `event_id` through the repo's
   active-memory read-path before the soft-delete (bounded 10k-row scan of the exact
   scope; `repo.py` was off-limits this stream). Consequence: re-forgetting an
   already-forgotten memory reports `index_purge_skipped` (the read-path lists active
   rows only) — a repo read-path exposing the event_id would close that tail; see the
   `rebuild_from_events` note below. Evidence:
   `extensions/memory/test_server_forget_purge.py` (10 tests: purge wiring with the
   record event_id, all three degradation envelopes, cross-user/unknown/bad-key
   never touch the index);
   changelog [`../changelogs/2026-09-27-forget-index-purge.md`](../changelogs/2026-09-27-forget-index-purge.md).
2. **Idempotent replay orphans a duplicate `claim_content` row.** `record_memory`
   appends the event, then unconditionally INSERTs a new `claim_content` row
   (`repo.py:1044-1055`) *before* the `ON CONFLICT (event_id) DO NOTHING` guard on
   `memories` (`repo.py:1057-1068`) and its replay fallback (`:1081-1089`). Replaying
   with the same idempotency key correctly dedupes the `memories` row but still inserts a
   second, unreferenced content row — orphaned PII that forget can never reach.
3. **`search_corpus` has no tenant↔dataset binding.** The tool takes a caller-supplied
   `dataset_id` and authenticates to RAGFlow with the single server-side
   `RAGFLOW_API_KEY` (`server.py:704-771`). Any caller who knows (or guesses) a dataset id
   searches it, cross-tenant, under the server's authority. Compare the wedge's own
   `RagflowIndex.search`, which enforces a `wedge_tenant` metadata filter
   (`ragflow_index.py:246-251`).

   > **RESOLVED 2026-09-27 (stream 2 of
   > [`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md))** —
   > all four corpus tools (`search_corpus`, `corpus_upload`, `corpus_parse`,
   > `corpus_documents`) now resolve the dataset server-side from the authenticated
   > identity via the `RagflowIndex.ensure_dataset(tenant)` convention — the same
   > resolution path `upsert_memory` already takes. A caller-supplied `dataset_id`
   > is honored only when it matches the identity's resolved tenant dataset; any
   > other id collapses to the ownership-404 `NOT_FOUND` envelope (the repo's
   > cross-tenant shape) and is never probed against RAGFlow. The
   > `RAGFLOW_CORPUS_DATASET_ID` env default was removed (breaking config change).
   > Convention-based binding proved sufficient — migration `0005` (binding table)
   > was not needed. Evidence: `extensions/memory/test_server_corpus_binding.py`
   > (new, tenant-bound stub index over rolled-back `api_keys`), plus the existing
   > `test_server_corpus.py` suite; see
   > [`../changelogs/2026-09-27-corpus-tenant-binding.md`](../changelogs/2026-09-27-corpus-tenant-binding.md).
   > *Forward note (not built): a future team-shared dataset can be added as a
   > second bound dataset per identity — extend the resolution to return the
   > tenant dataset plus explicitly shared team datasets and accept a matching
   > `dataset_id` against either; design discussion lives in
   > [`2026-09-27-team-shared-memory-design.md`](2026-09-27-team-shared-memory-design.md).*
4. **Recall caps are count-only with unlimited SQL reads.** `recall_investigation` caps
   findings/citations by count (`recall.py:49,52`) but nothing bounds characters/tokens,
   and its three SELECTs have no SQL LIMIT (`repo.py:826-867`) — the full scoped history
   is loaded before `select_salient` trims it. A long investigation means an oversized
   tool response and a heavy query.

   > **RESOLVED 2026-09-27 (stream 3):** the three recall SELECTs now carry SQL LIMITs —
   > `recall_fetch_limits()` = a 10× headroom over the selection-layer count caps
   > (70 findings / 70 ruled-out / 280 provenance rows; deterministic
   > `ORDER BY created_at, id` tiebreak), and `recall_investigation` exposes an optional
   > `budget_chars` (default 6000) that packs the envelope highest-salience-first —
   > items dropped whole, never truncated — with an honest
   > `budget: {limit, used, dropped, fetch}` block (`used <= limit` by construction).
   > Proven by `test_recall_budget.py` and `test_integrity_polish.py` (71-finding and
   > 281-provenance truncation end-to-end); see
   > [`../changelogs/2026-09-27-recall-budgets-integrity.md`](../changelogs/2026-09-27-recall-budgets-integrity.md).

Also: `RagflowIndex.rebuild_from_events` is an explicit `NotImplementedError`
(`ragflow_index.py:484-490`) — there is no way to rebuild the index from the event log
after any of the above is fixed.
**DECIDED 2026-09-27 (stream 1): stays an explicit stub.** A faithful rebuild is not
thin over the existing repo seam: `upsert_memory` is fed `(tenant, event_id, text,
meta)` by `MemoryRepo._project_to_index`, but the repo exposes no read-path returning
those fields tenant-wide — `recall_memories` is per-(tenant, user, namespace, thread),
active-only, and LIMIT-bounded, and there is no event-log replay reader or tenant user
enumeration. A rebuild over that seam would silently miss rows (forgotten/redacted
content, other users, out-of-window scopes) while looking like success. The enabling
seam is a repo concern (out of scope here — `repo.py` has another owner): a
tenant-scoped active-memory read exposing `(event_id, content, kind, namespace,
thread_id)`, or an event-log replay reader. Rationale and evidence:
changelog [`../changelogs/2026-09-27-forget-index-purge.md`](../changelogs/2026-09-27-forget-index-purge.md).

## Risk

Trust erosion in the one layer that is supposed to be the privacy moat: forgotten data
stays searchable (gap 1), replay leaks duplicate PII that redaction misses (gap 2), the
corpus tool bypasses tenant isolation by design (gap 3), and recall cost/response size
grows unboundedly with history (gap 4). Gaps 1–2 are correctness/privacy bugs, not
enhancements.

## Bounded fix prompt

1. Wire `forget` to the index: thread `RagflowIndex` into the forget path (the repo
   already returns the `event_id`) and call `delete_memory(tenant, event_id)`; on index
   degradation, surface a warning instead of silent success. Add a test with a stub index
   asserting the delete is invoked.
2. Move the `claim_content` INSERT inside the created-check (skip it on replay), or key
   content by `event_id` and reuse the row; test a replayed `record_memory` for a single
   content row.
3. Bind `search_corpus` to the authenticated identity: resolve `dataset_id` server-side
   from the caller's tenant (or enforce a `wedge_tenant` metadata condition like
   `RagflowIndex.search` does); reject cross-tenant ids with NOT_FOUND-shaped output.
4. Add `LIMIT` to the three recall SELECTs (plus a generous headroom factor) and a
   char/token budget to the `why` envelope; test with an investigation larger than the
   cap.
5. While touching the index, decide whether `rebuild_from_events` stays an explicit stub
   (documented) or gets implemented as a batch re-upsert.

## Acceptance checks

- `pytest extensions/memory/test_server.py extensions/memory/test_repo.py
  extensions/memory/test_ragflow_write_through.py` green, including new tests for the
  four fixes above.
- A forget-then-search round trip against a stub/live index returns no forgotten content.
- `search_corpus` with another tenant's `dataset_id` yields no chunks.

## Why deferred

The 2026-09-27 audit was a read-only docs sync; these are behavior changes (new call
sites, SQL changes, new budget logic) needing their own TDD loop and review. The wedge is
otherwise working, so each gap is recorded here as a bounded, independently fixable unit.
