# 2026-09-29 — Corpus retention: team corpus documents outlive memory retention policies

## Status: RESOLVED 2026-09-29 (lane B of [`../plans/2026-09-29-close-2026-09-29-gaps.md`](../plans/2026-09-29-close-2026-09-29-gaps.md))

**RESOLVED 2026-09-29.** `enforce_team_retention` now purges expired team corpus
documents via RAGFlow REST — document delete FIRST, then one
`corpus_retention_purged` audit event per document (idempotency key
`retention:<dataset_id>:<document_id>`); per-document failure = skip + count +
retry next run; the `memory_retention_enforced` summary gains
`corpus_purged`/`corpus_failures` (existing keys unchanged); a no-policy team
makes zero enumeration calls; ledger rows are never deleted; the dataset
always survives. Age basis = RAGFlow document `create_time` (epoch
milliseconds in v0.27.2 — the client normalizes ms→s, pinned by tests;
ingest time, not source-document time — documented caveat). New persisted
gate `scripts/ci/gate_team_corpus_retention.py` live **25/25 ×2 runs,
residue 0** (rerun no-op proven; SKIP semantics intact). TDD: 9 tests in
`extensions/memory/test_retention_corpus.py` + 7 hermetic client tests in
`tests/extensions/test_ragflow_index_corpus.py`. Evidence:
[`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md).
Body below kept for the record.

## What is wrong

Per-team retention enforcement (followups M6, migration 0008) purges only the
`memories` projection and its RAGFlow index copy (`extensions/memory/retention.py::enforce_team_retention`):
expired `memories` rows are hard-deleted, each row's semantic-index document is
purged first, orphaned `claim_content` is swept, and the audit ledger records
`memory_retention_purged` / `memory_retention_enforced`. Team **corpus**
documents — files ingested via `corpus_upload` into the per-team dataset
`agent-memory::<team_id>` (`extensions/memory/ragflow_index.py`, dataset bound
server-side per authenticated tenant) — are NOT touched by enforcement. A team
with a 30-day retention policy keeps its expired memories purged while corpus
uploads of the same age remain searchable in RAGFlow indefinitely.

## Risk

Compliance expectation gap: a team retention policy reads as "nothing in this
team's memory outlives N days", but the corpus half of the team namespace
(large uploaded documents, often the PII-heaviest surface) silently outlives
it. The divergence is invisible until an audit compares policy age vs corpus
content age.

## Bounded fix prompt

Extend `enforce_team_retention` to the team corpus in the same pass:

- Enumerate the team's corpus documents (RAGFlow REST, per-team dataset
  `agent-memory::<tenant>`) older than the policy; purge each document via the
  existing REST delete path with the same **index-purge-FIRST, skip-and-retry-
  next-run** ordering M6 established for memory rows (an item failure aborts
  only that item and is recorded in the run summary).
- Audit each purged document under the team tenant with a distinct verb
  (e.g. `corpus_retention_purged`) plus the `memory_retention_enforced`
  summary counts extended with corpus items/failures. Idempotency: derive a
  stable per-document key (e.g. `retention:<dataset_id>:<document_id>`).
- Decide explicitly what "age" means for corpus rows (RAGFlow document
  `create_time` vs the wedge-side upload event time) and document the basis.
- Keep the `investigation_events` ledger-retained-by-design rule: corpus
  retention also purges content, never ledger rows.
- Guard `corpus_documents` enumeration with `to_regclass`/`dataset-bound`
  checks so the enforce path stays existence-tolerant like the M8 CI gates.

## Acceptance checks

- A team with a policy and a corpus document older than the window: enforce
  purges the memory rows AND the corpus document; both disappear from live
  `search_corpus`; residue 0 (dataset itself survives — only aged documents
  go).
- Rerun is a no-op (no duplicate audit events; idempotency keys stable).
- Index/REST failure on one document leaves that document in place, records
  the failure in the summary, and the next run retries it.
- A team without a policy remains a pure no-op (nothing written, nothing
  purged).
- Live gate: same shape as the M6 retention gate (backdated corpus upload,
  enforce, live RAGFlow verification), residue 0.

## Why deferred

Review-locked at followups-M6 scope: the milestone's purge unit is the
`memories` projection, and corpus retention was recorded as a separate future
item in the plan's NOT-in-scope section
([`../plans/2026-09-28-team-shared-memory-followups.md`](../plans/2026-09-28-team-shared-memory-followups.md)).
Picking it up needs its own plan (age-basis decision + RAGFlow REST purge
semantics + audit shape), not a drive-by extension. Recorded 2026-09-29 (M9).
