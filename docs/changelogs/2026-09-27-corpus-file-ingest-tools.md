# 2026-09-27 — Corpus file-ingest MCP tools (option (b))

**Stream B** of the umbrella plan
[`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md).
All work TDD (failing tests first). Closes (in code)
[`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md)
— **live verification: pending lead integration** (see the issue file; the live
upload → parse → chunk → retrieval run is the lead's integration step after the
embedding-bind fix lands).

## Decision

Option **(b) — wrap the new REST surface** (lead-decided): keep upstream's 3-tool vendored
server (`ragflow/mcp/server/server.py`) untouched; no `api/frontend.py` / Flask-Login
resurrection. The file-ingest path is rebuilt as a thin local layer over
`/api/v1/datasets/{id}/documents` inside the platform's own MCP server, on the existing
`RagflowIndex` seam.

## What changed

- `extensions/memory/ragflow_index.py` — new corpus section, three thin never-raising
  wrappers over the httpx REST client (the venv ships no `ragflow_sdk`, so no SDK path is
  offered):
  - `upload_document(dataset_id, filename, content)` — multipart upload only; never
    auto-parses (upload → parse are explicit steps).
  - `parse_document(dataset_id, document_id, *, timeout_s=30.0, interval_s=0.5)` —
    triggers the parse task (`POST .../documents/parse`), then a bounded poll (same ~30 s
    discipline as `upsert_memory`) reporting the observed `run`: `DONE`/`FAIL`/`CANCEL`,
    or `RUNNING` when the bound expired — a timeout never masquerades as success.
  - `list_documents(dataset_id, *, page, page_size)` — document list + parse status.
  - `_NoOpRagflowIndex` mirrors all three, degrading to `None`.
- `extensions/memory/server.py` — three new authenticated tools (count **16 → 19**):
  - `corpus_upload(filename, content=|content_base64=, dataset_id=)` — exactly one content
    form required; bad input → closed `VALIDATION_ERROR`.
  - `corpus_parse(document_id, dataset_id=)` — trigger + bounded poll; `FAIL` surfaces as
    data (`run`, `progress_msg`), not swallowed and not faked.
  - `corpus_documents(dataset_id=, page=, page_size=)` — list + parse status.
  - Dataset selection: per-call `dataset_id` beats the new `RAGFLOW_CORPUS_DATASET_ID`
    env default; neither → `ragflow_dataset_required` degraded envelope. Unconfigured
    index → `ragflow_not_configured` degraded envelope — both the same honest style as
    `search_corpus`.
  - `build_server(*, repo, index, name)` gained an injectable `index` corpus seam
    (defaults to `RagflowIndex.from_env()`, or the injected repo's bound index).
  - **Ordering:** the corpus tools register between `search_memory` and `search_corpus`;
    `search_corpus` still registers **last** (`TOOL_ORDER` extended, load-bearing
    memory-verbs-first contract unchanged).
- Tests (all mocked, no live RAGFlow):
  - `tests/extensions/test_ragflow_index_corpus.py` (new, 11) — scripted fake httpx
    client: upload normalization, trigger+poll to DONE, FAIL surfacing, timeout bound,
    list normalization, no-op degradation.
  - `extensions/memory/test_server_corpus.py` (new, 27) — recording stub index over the
    rolled-back `api_keys` recipe: happy paths, env-vs-per-call dataset resolution,
    unconfigured/no-dataset/index-failure degraded envelopes, `VALIDATION_ERROR`
    envelopes, bad-key `UNAUTHORIZED` without touching the index, and DSN-down →
    `MEMORY_STORE_UNAVAILABLE` (fail closed, never ingest under an unverified identity).
  - `extensions/memory/test_server.py` — ordering assertions updated for the 19-tool
    order (memory verbs first, corpus block after `search_memory`, `search_corpus` last).

## Evidence

- `pytest -q extensions/memory`: **206 passed** (baseline 179 + 27 new).
- `pytest -q tests/extensions`: **20 passed, 3 skipped** (the skips are the env-gated
  live RAGFlow classes).
- `ruff check extensions/memory tests/extensions/test_ragflow_index_corpus.py`: clean.
- Live tool list verified programmatically: 19 tools, tail =
  `search_memory, corpus_upload, corpus_parse, corpus_documents, search_corpus`.

## Docs synced in this change

- [`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md)
  — option-(b) decision recorded, resolution section, acceptance statuses.
- [`../usage/corpus-file-ingest.md`](../usage/corpus-file-ingest.md) (new) — configuration,
  tool contracts, degraded behavior, the live-exercise procedure for the lead.
- [`../architecture/component-status.md`](../architecture/component-status.md) — the
  vendored "RAGFlow MCP server (3 tools)" row and drift item 10 only.

## Deliberately deferred

- Tenant↔dataset authorization for the corpus tools (any authenticated caller can ingest
  into the configured dataset) — stays in
  [`../issues/2026-09-27-memory-wedge-gaps.md`](../issues/2026-09-27-memory-wedge-gaps.md).
- Live upload → parse → chunk → retrieval — the lead's integration run; blocked here on
  stream A's embedding-bind fix.
- A pre-existing wedge observation for the lead (not changed): `upsert_memory`'s httpx
  path polls for `run == "DONE"` without ever triggering the parse task
  (`ragflow_index.py:_upsert_memory_httpx`) — with v0.27.2 upload leaving documents
  UNSTART, the write-through index likely never chunks memories until that is addressed.
