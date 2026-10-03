# 2026-09-27 — Wedge gap closure: forget-purge, corpus binding, recall caps, integrity, CI smoke

Live checklist. Four parallel streams, then lead integration.
Sources: [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md)
(gaps 1/3/4 + `rebuild_from_events` stub) and
[`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md)
(item 7 remainder), plus the CI-smoke corpus extension.

## Environment (verified 2026-09-27)

- Live loopback RAGFlow `:9380` with tenant default embedding
  `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen` (embedding blocker fixed same day).
- `source scripts/secrets.sh` → `AGENTS_MEMORY_DSN` (PG 18.4). Never quote secrets.
- Owner's parallel files — do not modify: `secrets.env`, `scripts/render_ragflow_conf.py`,
  `ragflow/deepdoc/parser/mineru_online.py`.
- Migration numbers: `0004` reserved for stream 3 (sources uniqueness, if needed),
  `0005` for stream 2 (binding table, only if the convention-based design proves insufficient).

## Streams

- [x] **1 — forget → vector-index purge** (coder): DONE 2026-09-27. `forget` calls
  `index.delete_memory(tenant, event_id)` (event_id resolved via a bounded scope scan —
  `forget_memory` does not return it); envelope reports `index_purged`/`index_warning`
  honestly. `rebuild_from_events` kept as explicit stub by decision (needs a
  tenant-scoped event-reader repo seam — recorded as follow-up). 10 new tests.
  Changelog `../changelogs/2026-09-27-forget-index-purge.md`.
- [x] **2 — corpus tenant↔dataset binding** (coder): DONE 2026-09-27.
  `_corpus_bound_dataset` resolves via `ensure_dataset(identity.tenant)`; explicit ids
  must match else NOT_FOUND-shaped (foreign id never probed);
  `RAGFLOW_CORPUS_DATASET_ID` removed (breaking config change, documented). 18 new
  tests. Changelog `../changelogs/2026-09-27-corpus-tenant-binding.md`.
- [x] **3 — recall caps + integrity polish** (coder): DONE 2026-09-27. SQL LIMITs
  (10× headroom, deterministic tiebreak); `pack_envelope` char budget
  (`budget_chars` default 6000, `budget` block); sources upsert + `title`/`metadata`;
  `confidence ∈ [0,1]`; narrative code-constrained to deterministic citations.
  Migration `0004_sources_ref_version_uidx.sql`. CI memory-gates recipe green on a
  throwaway PG 18.4 cluster (288 passed). Changelog
  `../changelogs/2026-09-27-recall-budgets-integrity.md`.
- [x] **4 — CI stdio smoke covers corpus tools** (coder): DONE 2026-09-27. Exact
  19-tool order assertion; degraded mode (CI) asserts honest envelopes; opt-in live
  mode (`SMOKE_LIVE_CORPUS=1` + `RAGFLOW_API_KEY`, no dataset env post-binding) runs
  upload→parse→search→cleanup with a bogus-id binding guard; ambiguity hard-fails.
  Changelog `../changelogs/2026-09-27-ci-smoke-corpus.md`.
- [x] **Integration (lead)**: DONE 2026-09-27. Live: remember→searchable→forget
  (`index_purged: true`)→gone; cross-tenant + bogus dataset → NOT_FOUND; budget block
  used≤limit; smoke live exit 0. Seam fixes: smoke cleanup `httpx.delete(json=)` →
  `httpx.request("DELETE", …, content=)`; `record_claim_provenance` tool forwards
  `source_title`/`source_metadata` (+pass-through test). Residue 0 (3 throwaway tenant
  datasets, all DB rows, tmp files). Gates 313+1 passed; live index 3/3; full suite
  207 passed; ruff clean. Changelog
  `../changelogs/2026-09-27-wedge-gap-closure-live.md`.

## Rules for all streams

- TDD; `.venv/bin/python -m pytest`; `.venv/bin/ruff check`. Do not commit.
- `server.py` / `ragflow_index.py` are shared: edit ONLY your named regions, re-read the
  file immediately before each edit, keep `old_string` tightly scoped, reformat nothing.
- Do NOT edit `docs/architecture/component-status.md` or any index README (lead syncs).
  Do NOT edit the status header of `2026-09-27-memory-wedge-gaps.md` (lead syncs) — only
  your own gap section. Each stream writes its own dated changelog.
- Unit/stub level only against RAGFlow (no scratch live datasets) — the lead runs live.
