# Personal-memory scenario gaps (wedge-local, pre-team-work)

**Recorded:** 2026-09-27 · **Source:** [`../architecture/personal-memory-scenarios.md`](../architecture/personal-memory-scenarios.md)
(3-persona evaluation)

> **Status: ALL ITEMS RESOLVED** (items 1–5 and 7 same-day 2026-09-27; item 7's
> remainder — sources upsert, `title`/`metadata` writes, `confidence ∈ [0,1]`,
> narrative citation fidelity — closed in the same-day gap-closure round; see
> [`../changelogs/2026-09-27-recall-budgets-integrity.md`](../changelogs/2026-09-27-recall-budgets-integrity.md)).
> **Item 6 RESOLVED 2026-09-29** (close-all-open-issues sweep, lane B): the
> embedding blocker was fixed 2026-09-27 (upload→parse→retrieval live green);
> the metadata half landed 2026-09-29 — `RagflowIndex.search` now asks RAGFlow
> for `include_metadata` enrichment and every hit carries the uploading
> document's `meta_fields` under `metadata` (`event_id`, `namespace`,
> `thread_id`, `kind`), so a hit traces back to its scope (namespace
> `investigation` ⇒ `thread_id` IS the investigation id); `search_corpus` hits
> honestly carry no namespace/thread_id and instead expose `document_id` +
> `dataset_id` for corpus-document trace-back. TDD in
> `extensions/memory/test_ragflow_index.py`, `test_server_corpus_binding.py`,
> `test_server.py`; live-verified against the loopback RAGFlow (hit →
> `repo.recall` resolves the investigation, zero residue).
> The separate tenant↔dataset binding point is RESOLVED in
> [`2026-09-27-memory-wedge-gaps.md`](2026-09-27-memory-wedge-gaps.md).

<details><summary>Original record (why these were recorded, not fixed immediately)</summary>

The 3-persona audit found the personal-memory design *insufficient as-is*, but its top fixes
are small and wedge-local (no RAGFlow dependency except #6). Fix order suggested by the audit:
1–4 first (promise-breaking or trust hazards), then 5–7.

</details>

## 1. ✅ Citation-quote redaction is unreachable (BLOCKER, promise broken)

> **RESOLVED 2026-09-27: `redact_quote` tool + `repo.redact_claim_content` (event verb `claim_content_redacted`, idempotent, cross-user NOT_FOUND); read-path suppression proven by TDD.**

- `record_claim_provenance`'s description promises a forgettable quote ("stored as redactable
  content… forgettable on request", `extensions/memory/server.py:401-403`), and the read paths
  honor redaction (`repo.py:879`, `:953-966`) — but the **only** redaction writer is
  `forget_memory` on the `memories` table (`repo.py:1264-1274`). No tool or repo method
  redacts a `claim_content` row referenced by `claim_provenance`.
- **Fix:** add `redact_claim_content` (repo + MCP tool, e.g. `redact_quote(claim_id | provenance_id)`),
  reusing the same redaction write; also purge the RAGFlow write-through copy (already tracked
  in [`2026-09-27-memory-wedge-gaps.md`](2026-09-27-memory-wedge-gaps.md)).
- **Acceptance:** TDD — redact a pinned quote, then `provenance_for` returns `quote: None,
  redacted: true` and `recall_investigation`'s `why` suppresses it; idempotent replay safe.

## 2. ✅ `search_corpus` mock results carry no `degraded` flag (trust hazard)

> **RESOLVED 2026-09-27: mock fabrication removed; unconfigured now returns `degraded: true` + empty results with a human reason.**

- Unconfigured branch returns fabricated `MOCK-DOC-n` results distinguished only by
  `source: "mock"` (`server.py:715-733`); the failure branch *does* set `degraded`
  (`server.py:764-771`). An evidence-driven user can cite a mock as real.
- **Fix:** return the same `degraded: true, results: []` envelope as `search_memory` when
  unconfigured (or an explicit `mock: true` flag surfaced prominently).
- **Acceptance:** tool contract test asserting the unconfigured response is unmistakably
  non-evidence.

## 3. ✅ Investigations are undiscoverable over MCP

> **RESOLVED 2026-09-27: `list_investigations` exposed as MCP tool; cross-user isolation test added.**

- `list_investigations` exists in the repo (`repo.py:714-797`) and CLI (`cli.py:203-214`) but
  is absent from `TOOL_ORDER` (`server.py:247-262`); `list_my_memory`/`recall_latest` cover
  only the `memories` table. An agent that loses a UUID cannot resume.
- **Fix:** expose `list_investigations` (scoped, paginated, title/counts/last_activity) as an
  MCP tool.
- **Acceptance:** two-investigation isolation test over the stdio server; resume flow without
  out-of-band UUID.

## 4. ✅ No time-range / delta filtering anywhere

> **RESOLVED 2026-09-27: `since`/`until` (half-open `[since, until)`, UTC) on recall / recall_investigation / list_investigations / list_my_memory; `created_at` now returned by `provenance_for`.**

- No `created_at` predicates exist on any recall/list surface (grep-verified); "what changed
  since last week" is unanswerable; `provenance_for` doesn't even return `created_at`
  (`repo.py:951-968`).
- **Fix:** add optional `since`/`until` (ISO date) params to `recall`, `recall_investigation`,
  `list_investigations`, `list_my_memory`; include `created_at` in provenance output.
- **Acceptance:** boundary tests (inclusive/exclusive semantics documented); weekly-brief
  scenario test.

## 5. ✅ Cross-scope recall is impossible

> **RESOLVED 2026-09-27: opt-in `cross_scope=true` on `recall` unions namespaces for the same identity only (isolation test included); the `agent` vs `default` silo is kept deliberately and bridged by cross-scope (decision recorded in the plan).**

- `recall_memories` requires exact `(namespace, thread_id)` (`repo.py:1139-1144`); the `/agent`
  slice writes namespace `"agent"` (`orchestrator.py:32`) while MCP `remember` defaults to
  `"default"` (`server.py:535-536`) — episodes are invisible across surfaces.
- **Fix:** add an opt-in cross-scope query (e.g. `namespace=None` = all namespaces for the
  identity) and align/namespace-map the `agent` vs `default` split.
- **Acceptance:** isolation invariant preserved (never crosses `tenant,user`); namespace-silo
  regression test.

## 6. ✅ Semantic search end-to-end (blocked + metadata loss)

> **RESOLVED 2026-09-29** (close-all-open-issues sweep, lane B). The embedding
> blocker was fixed 2026-09-27 (see
> [`2026-09-27-embedding-blocker-verification.md`](2026-09-27-embedding-blocker-verification.md));
> the metadata half landed now: the wedge already uploaded `namespace` /
> `thread_id` with every index-projected write (`record_finding` /
> `record_ruled_out` / `record_claim_provenance` / `record_memory`) plus
> `event_id` on every document, but `RagflowIndex.search` dropped everything
> but content/score/ids.  `search` now requests RAGFlow's
> `include_metadata` chunk enrichment (vendored v0.27.2 retrieval endpoint)
> and each memory hit carries `metadata` — the document's uploaded
> `meta_fields` — so a hit traces back: `namespace == "investigation"` means
> `metadata.thread_id` IS the investigation id and `metadata.event_id` is the
> event.  `search_corpus` hits honestly have no `namespace`/`thread_id`
> (corpus files are not scoped memory) and now expose what exists for
> trace-back — `document_id` + `dataset_id` (plus `source_ref`), resolvable
> via `corpus_documents`.  TDD in `test_ragflow_index.py` (new),
> `test_server_corpus_binding.py`, `test_server.py`; live-verified through
> the real index (remember → search → hit carries the metadata → hit
> resolves via `repo.recall` to its investigation; nonce-scoped dataset
> deleted, zero residue).

- Design-complete-but-blocked: embedding-bind bug (`ragflow/todo.md:230-240`). Additionally
  design-missing: hits drop the uploaded `namespace`/`thread_id`/`event_id` metadata, so a hit
  can't trace back to its investigation.
- **Fix:** after the embedding fix (tracked in
  [`2026-09-27-embedding-blocker-verification.md`](2026-09-27-embedding-blocker-verification.md)),
  return the scope metadata with each hit.
- **Acceptance:** live test unskipped and green; hit → source investigation resolvable.

## 7. Integrity polish (small, independent) — ✅ fully resolved

> **Resolved 2026-09-27 (stream 3):** all five bullets closed. (a)
> `record_finding.status` validated against `recall.FINDING_STATUSES`
> (`open|decided|closed|resolved`; `ValidationError` otherwise). (b) `sources`
> upserts by `(tenant, user_id, investigation_id, source_ref, source_version)`
> — one logical source row per citation target, last citation's
> `source_title`/`source_metadata` winning (new optional
> `record_claim_provenance` params; the MCP tool surface for them is a
> one-line follow-up for the lead — repo/CLI seam is live) — backed by unique
> index `sources_ref_version_uidx` (migration `0004`, with a dedupe backfill
> that repoints `claim_provenance.source_id`). (c) `confidence` validated
> `∈ [0,1]` at the write path (`ValidationError`, field-tagged; bool/NaN/inf
> rejected). (d) the LLM-narrative path (dormant — no key) is now
> citation-faithful by contract: the payload carries a closed, deterministic
> `citations` index and the narrative may only cite via in-range `[n]` markers;
> any out-of-range marker discards the narrative and falls back to the
> deterministic rendering. One TDD test per bullet lives in
> `test_integrity_polish.py` (DB) and `test_recall_budget.py` (narrative
> fidelity); see
> [`../changelogs/2026-09-27-recall-budgets-integrity.md`](../changelogs/2026-09-27-recall-budgets-integrity.md).

- `record_finding.status` unvalidated (typo silently mis-files decided/open — `repo.py:437-438`
  vs `recall.py:54`); duplicate `sources` row per citation event (`repo.py:614-637`);
  `sources.title`/`metadata` never written; `confidence` unbounded; LLM narrative has no
  citation-preservation guarantee (`recall.py:500-530`).
- **Fix:** validate status against the recognized set, upsert sources by `(source_ref,
  source_version)`, validate `confidence ∈ [0,1]`, and keep the narrative constrained to the
  deterministic `why` citations.
- **Acceptance:** one TDD test per bullet.
