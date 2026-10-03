# 2026-09-27 — Recall budgets + integrity polish (wedge gap 4, scenario item 7)

Stream 3 of the wedge-gap closure plan
([`../plans/2026-09-27-wedge-gap-closure.md`](../plans/2026-09-27-wedge-gap-closure.md)).
Closes gap 4 of
[`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
and the remainder of item 7 of
[`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md).
No commit (dev-worker round; the lead integrates).

## Mission A — recall caps (gap 4)

- **SQL LIMITs on the three recall SELECTs** (`repo.py` `MemoryRepo.recall`),
  derived from the selection-layer count caps with a documented **10× headroom**
  (`recall.RECALL_FETCH_HEADROOM`): `recall_fetch_limits()` = 70 findings,
  70 ruled-out, 280 provenance rows (10 × `DEFAULT_TOP_N` and 10 ×
  `DEFAULT_TOP_N` × `_MAX_CITES_PER_CLAIM` respectively). Rows are kept
  oldest-first with a deterministic `ORDER BY created_at, id` tiebreak (PG
  `now()` ties rows written in one transaction); truncation is surfaced via the
  envelope's `budget.fetch` block (`returned == limit` ⇒ more rows may exist).
- **Char budget on the compressed envelope** — `recall.pack_envelope`:
  deterministic greedy packing, highest salience first
  (`what_matters_now` → `why` → `still_open` → `decided`), skip-continue with
  per-axis drop counts. Cost model is a documented char proxy (no tokenizer
  dependency): `len(item) + 4` (JSON quotes + separator allowance), so
  `used <= limit` holds by construction. The `why` string packs clause-by-clause
  on the renderer's `" | "` joiner. The four axes are always present in the
  packed envelope (possibly empty); items are dropped whole, never truncated.
- **Envelope contract**: when a budget is applied, the result carries
  `budget: {limit, used, dropped: {what_matters_now, why, still_open, decided},
  fetch: {findings|ruled_out|provenance: {limit, returned}}}`.
- **`recall_investigation` tool** gains optional `budget_chars`
  (default `recall.DEFAULT_ENVELOPE_CHAR_BUDGET` = 6000), so tool responses are
  bounded and self-reporting out of the box; count caps (top-N,
  citations-per-claim) still apply before packing. `MemoryRepo.recall` and the
  CLI keep `budget_chars=None` (legacy unbounded shape) unless asked —
  `Recall.to_dict()` only adds the `budget` key when a pack ran.

## Mission B — integrity polish (item 7 remainder)

- **`sources` upsert by `(tenant, user_id, investigation_id, source_ref,
  source_version)`** (`repo.py` `record_claim_provenance`): repeated citations of
  the same document now share ONE sources row instead of duplicating one per
  citation event; the newest citation's title/metadata refresh the row (last
  write wins; the row keeps its first event_id). Backed by migration **0004**
  (`sources_ref_version_uidx`, `NULLS NOT DISTINCT` so an unspecified
  `source_version` still dedupes — PG15+; CI runs PG16), whose backfill dedupes
  pre-existing duplicates (oldest row kept) after repointing
  `claim_provenance.source_id` so the FK never blocks.
- **`sources.title` / `sources.metadata` are written** — new optional
  `source_title` / `source_metadata` params on `record_claim_provenance`; the
  event payload stays structure-only (`has_title`, `source_metadata_keys`).
  MCP tool surface for the two params is a deliberate follow-up for the lead
  (server.py regions outside this stream's boundary); the repo/CLI seam is live.
- **`confidence ∈ [0, 1]` at the write path** — field-tagged `ValidationError`
  in the same style as the 2026-09-27 `status` validation; bools, NaN, and inf
  are rejected; nothing is written on failure.
- **LLM-narrative citation fidelity** (`recall.narrate`): the slice payload now
  carries a closed, deterministically ordered `citations` index (the slice's
  real `why` receipts, deduped on source_ref+stance+quote); the narrative may
  reference citations ONLY via in-range `[n]` markers into that index, and any
  out-of-range/hallucinated marker discards the whole narrative and falls back
  to the deterministic heuristic rendering (same graceful-fallback posture as
  an LLM error). The httpx system prompt instructs the marker grammar. The path
  is dormant (no LLM key configured) but the contract is code-enforced.

## Migration

- `extensions/memory/migrations/0004_sources_ref_version_uidx.sql` — dedupe
  backfill (repoint then delete) + `sources_ref_version_uidx` unique index.
  Applied to the dev DB via `python -m extensions.memory.migrate` (idempotent;
  `migrate.py` discovers `*.sql` lexicographically, so
  `scripts/ci/run_memory_gates.sh` picks it up with no recipe change).

## Verification

- `.venv/bin/python -m pytest -q extensions/memory extensions/auth` — **288
  passed** (includes new `test_recall_budget.py` (20, pure) and
  `test_integrity_polish.py` (22, DB rollback-isolated; 71-finding and
  281-provenance truncation end-to-end)).
- `.venv/bin/ruff check extensions/memory` — clean.
- Two pre-existing assertions in `test_server.py`
  (`test_recall_investigation_returns_compression`,
  `test_recall_investigation_since_window_tool`) now expect the additive
  `budget` key — consequence of the tool's new default budget; no other shared
  test touched.

## Follow-ups for the lead

- Issue headers (wedge-gaps lines 1–9, scenario-gaps top status block) still
  list gap 4 / item-7 remainder as open — single-writer header sync at
  integration.
- MCP `record_claim_provenance` tool: expose `source_title`/`source_metadata`
  params (one keyword each) when a stream owns that region.
- `smoke_live_stdio.py` (stream 4) may want to assert the new `budget` block on
  the recall tool's envelope.
