# 2026-09-27 — Forget purges the RAGFlow vector index (wedge gap 1)

**Plan:** [`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md) (stream 1)
· **Issue:** gap 1 + the `rebuild_from_events` stub decision in
[`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md).
TDD (failing tests first).

## What changed

`forget` soft-deleted only in Postgres; the copy projected into the per-tenant
RAGFlow dataset by `RagflowIndex.upsert_memory` stayed searchable. Now the
`forget` tool (region #12 in `extensions/memory/server.py`) purges the index
copy in the same call and reports the outcome honestly:

- **Purge wiring.** After `MemoryRepo.forget_memory` succeeds, the tool calls
  `RagflowIndex.delete_memory(tenant, event_id)` with the *authenticated*
  tenant and the memory's **original record event_id** — the key
  `upsert_memory` wrote the document under (the `memory_forgotten` tombstone
  event is never the key).
- **Warning envelope contract** (Postgres remains the source of truth — the
  forget itself always succeeds; only the purge state is reported):
  - `index_purged: true` — the index copy was removed (or was already gone).
  - `index_purged: false` + `index_warning` — one of:
    - `ragflow_not_configured` — no index / no-op index (`RAGFLOW_API_KEY`
      unset); the no-op index is never even called.
    - `ragflow_delete_failed[: detail]` — the delete returned `False` or
      raised (RAGFlow down); the exception type/message is included when
      available. Never fails the forget.
    - `index_purge_skipped` — the record `event_id` could not be resolved
      through the repo read-path (see the seam caveat below), so no delete
      ran; the envelope says so instead of faking a purge.
- **Seam caveat (worked around, repo change reported).** The issue assumed
  `forget_memory` returns the `event_id`; its envelope actually carries only
  `(memory_id, status)` (verified against HEAD and the working tree), and
  `repo.py` is owned by another stream. The tool therefore resolves the
  event_id *before* the soft-delete via `repo.recall_memories(scope,
  limit=10_000)` — a bounded scan of the exact (tenant, user, namespace,
  thread) scope, which already exposes `event_id` per active row. Two
  consequences, both honest in the envelope:
  - Re-forgetting an already-forgotten memory cannot resolve the event_id
    (the read-path lists active rows only) → `index_purge_skipped`. A repo
    read-path exposing `(memory_id → event_id)` for forgotten rows would
    close this tail.
  - A memory older than the 10k-row scan window would hit the same branch
    (reported, never silently "purged"); 10k newer rows in one scope is far
    past anything the wedge writes today.
- **Auth isolation unchanged.** Cross-user forget is still NOT_FOUND and
  never touches the index; a bad key is UNAUTHORIZED and never touches it.

`RagflowIndex.delete_memory` needed no changes; `rebuild_from_events` keeps
its explicit `NotImplementedError` with a docstring now recording the
decision and the missing seam (below).

## rebuild_from_events: decision + rationale

**Kept as an explicit, documented stub** (not implemented). A faithful
batch re-upsert is **not thin over the existing repo seam**: `upsert_memory`
is fed `(tenant, event_id, text, meta_fields)` by
`MemoryRepo._project_to_index`, but the repo exposes no read-path returning
those fields tenant-wide —

- `recall_memories` is scoped per (tenant, user, namespace, thread),
  active-only, and LIMIT-bounded (no tenant-wide sweep, no forgotten rows);
- there is no event-log replay reader (`events` is append-only from the
  repo's public surface);
- there is no tenant → users enumeration (`list_memories` needs a user_id).

A "rebuild" over that seam would silently miss forgotten/redacted content,
other users' rows, and scopes beyond any scan limit — while looking like
success. Worse than no rebuild. The enabling seam is a **repo concern**: a
tenant-scoped active-memory read exposing `(event_id, content, kind,
namespace, thread_id)`, or an event-log replay reader. **Reported to the
lead as a repo follow-up** (repo.py was out of scope for this stream); the
`index_purge_skipped` tail above would also be closed by the same seam.

## Evidence

- New `extensions/memory/test_server_forget_purge.py` — 10 tests, all red
  before the wiring, green after:
  - `test_forget_purges_index_with_record_event_id` /
    `test_forget_purge_delete_uses_record_not_forget_event_id` —
    `delete_memory` invoked exactly once with `(authenticated tenant,
    record event_id)`; success envelope `index_purged: true`, no warning.
  - `test_forget_noop_index_warns_and_never_calls_delete` /
    `test_forget_index_missing_when_repo_built_without_one` —
    `ragflow_not_configured` warning envelope; no-op index never called;
    forget still `forgotten`.
  - `test_forget_delete_returns_false_warns` /
    `test_forget_delete_raises_warns_not_fails` — `ragflow_delete_failed`
    warning envelope (exception detail included on raise); forget never
    fails.
  - `test_forget_already_forgotten_reports_purge_skipped` — honest
    `index_purge_skipped` on re-forget; the purge ran exactly once.
  - `test_forget_cross_user_is_not_found_and_never_touches_index` /
    `test_forget_unknown_memory_is_not_found_and_never_touches_index` /
    `test_forget_bad_key_is_unauthorized_and_never_touches_index` — the
    index is untouched on every non-owner path.
- `pytest -q extensions/memory/test_server_forget_purge.py`: **10 passed**.
- `.venv/bin/ruff check extensions/memory/server.py
  extensions/memory/ragflow_index.py
  extensions/memory/test_server_forget_purge.py`: clean.

## Notes for the lead (live integration)

- Live round-trip to run: `remember` (live RAGFlow) → `forget` → expect
  `index_purged: true`; then `search_memory` for the forgotten text returns
  no chunks (the per-tenant dataset document is deleted). With
  `RAGFLOW_API_KEY` unset the same flow must return
  `index_purged: false` + `ragflow_not_configured` while recall shows the
  memory forgotten.
- `redact_quote` still does **not** purge the index (its tool description's
  tracked-gap note remains accurate for that verb; only `forget` purges).
- Suite-wide state at handoff: 23 failures in `test_server_corpus.py` /
  `test_server_corpus_binding.py` were observed mid-run, all from stream 2's
  in-flight corpus-binding edits (`StubCorpusIndex` has no `ensure_dataset`
  yet; foreign-`dataset_id` rejection not yet wired) — outside this
  stream's regions and test files.
