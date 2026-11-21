# Memory index projections and index purges run without an RLS context

- **Recorded:** 2026-11-21 (rescue Phase 11 exit run; see
  [the P11 exit record](../changelogs/2026-11-20-rescue-p11.md#open-items))
- **Status:** resolved 2026-11-21 in the rescue Phase 12 exit run (`0441f13`; see
  [the P12 exit record](../changelogs/2026-11-20-rescue-p12.md)). The purge paths had already
  moved to `acting(...)` in `0e4a3c7`; `0441f13` passes the writing member through
  `_project_to_index`. Found during a live check; outside the Phase 11 scope (row-level
  security is Phase 12, SECU-10).

## What is wrong

Under migration 0019, every binding lookup on the `am_app` engine needs a checked context.
`RagflowIndex._resolve_dataset` (`extensions/memory/ragflow_index.py:216`) reads the memory
binding with `store.bound_dataset_id(scope_id, purpose, user=self._user)`. On the bare index
`self._user` is `None`, so `am_set_context(<workspace>, NULL)` refuses the context
(a team needs a member; a personal workspace needs `user = tenant`). The lookup raises
`NOT_FOUND`, which is logged and swallowed.

Callers that use the bare index instead of `acting(index, user)`:

- `MemoryRepo._project_to_index` (`extensions/memory/repo_index.py:92`), called from
  `extensions/memory/repo_memories.py:157` and `extensions/memory/repo_investigations.py:102`,
  `:154` and `:346` (`upsert_memory` projections);
- `extensions/memory/server_auth.py:367` (`index.delete_memory`, the forget/purge index copy);
- `extensions/memory/retention.py:248` (`_purge_index_copy`) when retention runs on the
  `am_app` engine (the HTTP route). The compose job runs over the owner DSN and is not affected.

Live evidence (platform on :8009, main QA database at 0019, 2026-11-21): each agent message in a
team workspace logged `dataset resolution for '<team>' failed: Not found.` followed by
`RAGFlow index projection upsert_memory returned no success` (3 occurrences in the exit run's
platform log). The read path (`repo_documents.search`) already uses `acting(...)` and works.

## Risk

- New memories are no longer copied into the RAGFlow memory dataset, so the semantic `search`
  over memories misses them. The Postgres write is unaffected.
- Forget reports `index_purged: false` with a warning even when the index copy exists.
- A retention run started over HTTP cannot purge index copies, so it skips the store deletes
  of those memories (the "index first" rule) and retries them on every run.

## Fix

Pass the acting user through: `_project_to_index(fn_name, *args, user=..., **kwargs)` runs
`getattr(acting(self._index, user), fn_name)`; the four callers pass `scope.user_id`.
`server_auth` and `retention._purge_index_copy` call `acting(index, user).delete_memory(...)`
with the caller's user (retention: the actor). `repo_memories.py` is at 500 lines, so its
change must not add a line.

## Acceptance

- A test in `extensions/memory/test_rls_paths.py` (pattern:
  `test_team_index_view_runs_as_the_member_under_rls`) proves `upsert_memory` and
  `delete_memory` on a team scope resolve the memory binding in the member's context under
  `rls_conn`, and fail closed without a member.
- Live: an agent message in a team workspace logs no `dataset resolution ... failed` line, and
  `forget` returns `index_purged: true`.

## Why recorded, not fixed

The Phase 11 exit run owns dataset behavior; this is an RLS gap in the memory projection path
(Phase 12), and the fix touches the shared repo seam used by every memory write. The release
exit (0.3.0) should take it with the RLS test debt.
