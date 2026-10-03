# 2026-09-27 — Wedge gap closure: lead live integration record

Umbrella plan: [`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md).
Stream changelogs: [forget-index-purge](2026-09-27-forget-index-purge.md),
[corpus-tenant-binding](2026-09-27-corpus-tenant-binding.md),
[recall-budgets-integrity](2026-09-27-recall-budgets-integrity.md),
[ci-smoke-corpus](2026-09-27-ci-smoke-corpus.md).

## Live evidence (real stdio MCP ↔ live loopback RAGFlow, two throwaway identities)

| Check | Result |
|---|---|
| `remember` → write-through index | nonce searchable via `search_corpus` (source `ragflow_corpus`) after a short settle |
| `forget` → index purge | `status: forgotten` + `index_purged: true`; nonce gone from corpus (polled) |
| `recall_investigation` budget | `budget` block present, `used ≤ limit` (default 6000 chars) |
| Cross-tenant corpus | identity B with A's dataset id → closed `NOT_FOUND` ("corpus dataset is not bound to this identity"); bogus uuid id → same; B's default resolution lands in B's own dataset, never A's |
| Smoke script live mode | `SMOKE_LIVE_CORPUS=1` → upload UNSTART → parse DONE (1 chunk) → 3 search hits → binding guard NOT_FOUND on bogus id → REST delete verified absent; exit 0 |

Probe notes: `search_corpus` truncates snippets (~400 chars) — checks must key on short
nonce phrases. `remember`'s write-through embedding settles in a few seconds; live probes
should poll rather than assert on first read.

## Seam fixes made during integration (lead)

- `scripts/ci/smoke_live_stdio.py`: cleanup used `httpx.delete(json=…)`, which httpx
  rejects — switched to `httpx.request("DELETE", …, content=json.dumps(…))`; live mode now
  passes no `dataset_id` (binding resolves), plus a bogus-id binding guard (stream-4
  follow-up, agent-29 resume).
- `extensions/memory/server.py` `record_claim_provenance` tool now forwards
  `source_title` / `source_metadata` to the repo (stream-3 follow-up), with a pass-through
  test in `extensions/memory/test_server.py`.

## Cleanup (residue 0)

- RAGFlow: the three throwaway tenant datasets (`integ-gap-a`, `integ-gap-b`,
  `smoke-integ`) deleted via REST (`success_count: 1` each).
- Platform DB: all rows for the three throwaway tenants deleted across
  `claim_provenance`, `findings`, `ruled_out`, `sources`, `memories`,
  `investigation_events`, `api_keys`, plus their `claim_content` rows by join —
  post-check counts all 0, including zero orphaned `claim_content`.
- `/tmp` probe scripts and key files removed.

## Suite state

- Gates (`extensions/memory` + `extensions/auth` + `extensions/claude-code-skills`):
  **313 passed** (then 314 with the new pass-through test).
- `tests/extensions/test_ragflow_index_live.py`: 3 passed unskipped.
- Full default suite (`-m "not e2e"`): 207 passed, 10 skipped.
- `ruff check extensions tests scripts`: clean.
- Stream 3 additionally ran the full CI memory-gates recipe on a throwaway PG 18.4
  cluster: 288 passed as `am_app` with all 4 migrations.

## Follow-ups recorded

- `RagflowIndex.rebuild_from_events` stays an explicit stub — needs a tenant-scoped
  event-reader seam in `repo.py` (recorded in the wedge-gaps issue, gap 1 section).
- `redact_quote` has no index exposure (quotes never enter the write-through index);
  no change needed.
