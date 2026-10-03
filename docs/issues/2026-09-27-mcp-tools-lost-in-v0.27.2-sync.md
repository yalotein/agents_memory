# 2026-09-27 — MCP tool surface lost in the v0.27.2 sync

> **Status 2026-09-27 (same day): RESOLVED in code — option (b), "wrap the new
> REST surface."** The agent-facing file-ingest path is restored as three corpus
> tools — `corpus_upload` / `corpus_parse` / `corpus_documents` — on the
> platform's **own** MCP server (`extensions/memory/server.py`, 16 → 19 tools,
> `search_corpus` still registered last). They are a thin layer over RAGFlow's
> `/api/v1/datasets/{id}/documents` (upload → parse → chunks), sitting on the
> existing `RagflowIndex` seam (`extensions/memory/ragflow_index.py`); upstream's
> 3-tool vendored server is untouched and `api/frontend.py`/Flask-Login stay
> deleted. **Live verification: PASSED 2026-09-27 (lead integration run)** —
> real stdio MCP session against the live loopback RAGFlow: upload →
> `run: UNSTART`, `corpus_parse` → `run: DONE` (1 chunk), `search_corpus` →
> real `ragflow_corpus` hit on the uploaded fixture (score 0.37, correct
> `source_ref`), `corpus_documents` → `DONE`; scratch dataset deleted and the
> throwaway `sk_am_` key removed (residue 0). Evidence:
> [`../changelogs/2026-09-27-corpus-live-integration.md`](../changelogs/2026-09-27-corpus-live-integration.md).
> Built under the umbrella plan
> [`../plans/2026-09-27-embedding-corpus-parity-fixes.md`](../plans/2026-09-27-embedding-corpus-parity-fixes.md);
> contracts and operator guidance:
> [`../usage/corpus-file-ingest.md`](../usage/corpus-file-ingest.md);
> evidence: [`../changelogs/2026-09-27-corpus-file-ingest-tools.md`](../changelogs/2026-09-27-corpus-file-ingest-tools.md).

## What is wrong

The 2026-09-26 vendored-RAGFlow sync to upstream v0.27.2 (commit `7afd3f2`, "Sync vendored
RAGFlow to upstream v0.27.2") replaced the locally-extended **49-tool** MCP server at
`ragflow/mcp/server/server.py` (25 `ragflow_*` SDK tools + 24 `ragflow_web_*` HTTP tools)
with upstream's **3-tool** server (`ragflow_retrieval`, `ragflow_list_datasets`,
`ragflow_list_chats`). Alongside it, the sync deleted:

- `ragflow/mcp_test/` — the tool-matrix integration evidence
  (`2026-01-28_integration_test.md`, `2026-01-28_tool_matrix.md/.json`)
- `ragflow/api/frontend.py` (112 lines) — the local Flask-Login web shim the
  `ragflow_web_*` tools proxied to

The old server survives only in git history:
`git show 6c0ec19:ragflow/mcp/server/server.py` (3478 lines, vs. 935 today). It held the
only agent-reachable **file ingest** verbs — `upload_documents_json`, `parse_documents_json`,
`add_chunk_json` (at old-server lines 1455, 1561, 1685) — the chat-session tools
(`ragflow_sessions_ask`), and the entire `ragflow_web_*` set including the PDF-annotation
tools (`ragflow_web_create_annotation`, `ragflow_web_create_highlight_annotation`,
`ragflow_web_list_annotations`, …, 24 distinct names). Current state is documented in
[`../architecture/component-status.md`](../architecture/component-status.md) (MCP row).

## Risk

Agents currently have **no file path into the RAGFlow corpus**: the 14 memory-wedge tools
store memory text, and the 3 surviving RAGFlow tools only retrieve/list. Requirement
"files as first-class information carriers" (see
[`../architecture/shared-memory-fit.md`](../architecture/shared-memory-fit.md)) is
unmet until this is restored or replaced. Everything downstream — demos, provenance with
real `dataset_id`/`document_id`, team datasets — waits on this seam.

## Bounded fix prompt

Choose one (record the decision in this file and in `component-status.md`):

- **(a) Rebase local tools onto v0.27.2.** Extract the 25 `ragflow_*` SDK tools + the
  annotation subset of `ragflow_web_*` from `git show 6c0ec19:ragflow/mcp/server/server.py`
  and port them onto the current server's HTTP-proxy style so they drive `/api/v1/*`
  (v0.27.2 routes). Restore a minimal `ragflow/mcp_test/` regression matrix.
- **(b) Wrap the new REST surface.** Keep upstream's 3-tool server and add a thin local
  tool layer over `/api/v1/datasets/{id}/documents` (upload → parse → chunks) instead of
  resurrecting SDK-tool internals.

Either way, do NOT resurrect `api/frontend.py` or the Flask-Login dependency — the
`ragflow_web_*` verbs must be re-pointed at `/api/v1` REST.

## Resolution (2026-09-27) — option (b)

**Decision: (b) wrap the new REST surface.** Rationale: the file-ingest verbs are the only
lost capability the memory wedge actually needs, and `/api/v1/datasets/{id}/documents`
already exposes all three steps (multipart upload, `POST .../documents/parse`, status via
`GET .../documents?id=`); re-porting 49 SDK tools would diverge from upstream far more than
the value returned.

What was built (TDD, mocked RAGFlow HTTP):

- `extensions/memory/ragflow_index.py` — three thin, never-raising httpx wrappers on
  `RagflowIndex`: `upload_document(dataset_id, filename, content)` (upload only, never
  auto-parses), `parse_document(dataset_id, document_id, *, timeout_s=30.0, interval_s=0.5)`
  (triggers the parse task, then a bounded poll — same ~30s discipline as `upsert_memory` —
  reporting the observed `run`: DONE / FAIL / CANCEL, or RUNNING on timeout), and
  `list_documents(dataset_id, *, page, page_size)`. The no-op index degrades all three to
  `None`.
- `extensions/memory/server.py` — three authenticated MCP tools over that seam:
  `corpus_upload` (utf-8 `content` OR base64 `content_base64` + `filename`), `corpus_parse`,
  `corpus_documents`. Dataset selection: per-call `dataset_id` beats the
  `RAGFLOW_CORPUS_DATASET_ID` env default. Unconfigured → the same honest `degraded`
  envelope style as `search_corpus`; a FAILED parse surfaces as `run: "FAIL"` + the parser
  message (data, not an error, not a fake success). Tenant↔dataset authorization stays the
  recorded debt in [`2026-09-27-memory-wedge-gaps.md`](2026-09-27-memory-wedge-gaps.md) —
  any authenticated caller can ingest into the configured dataset, by design, for now.
- Tests: `tests/extensions/test_ragflow_index_corpus.py` (11, scripted fake httpx client) +
  `extensions/memory/test_server_corpus.py` (27, recording stub index over the rolled-back
  `api_keys` recipe). Tool count 16 → 19; `search_corpus` still registers LAST.

## Acceptance checks

- An agent-facing **file ingest + retrieval** path works again via MCP: upload a file
  (e.g. the `what_is_agents_memory.md` fixture), parse it, and retrieve one of its chunks
  through the tool surface, with the run recorded in `ragflow/mcp_test/` (option a) or the
  equivalent doc (option b).
  **Status: PASSED live 2026-09-27 (lead integration run)** — fixture uploaded →
  parsed `DONE` (1 chunk) → retrieved via `search_corpus` (`source:
  ragflow_corpus`, score 0.37, correct `source_ref`) → listed `DONE` by
  `corpus_documents`, all over real stdio MCP against the live RAGFlow; cleanup
  residue 0. Record:
  [`../changelogs/2026-09-27-corpus-live-integration.md`](../changelogs/2026-09-27-corpus-live-integration.md).
- [`../architecture/component-status.md`](../architecture/component-status.md) MCP row and
  any "49 tools" mentions elsewhere in docs reflect the restored/wrapped state. **Done
  2026-09-27 (row + drift item 10).**
- Memory-wedge tests stay green: `pytest extensions/memory/test_server.py`. **Done
  2026-09-27** — full `extensions/memory` suite green (206 passed, incl. 27 new corpus
  tests).

## Why deferred

The 2026-09-27 audit was explicitly read-only (docs sync, no behavior changes), and the
restore-vs-replace choice needs an owner decision on how far to diverge from upstream
`ragflow/mcp/server/server.py`. The 3-tool server keeps `search_corpus`-style retrieval
mock-fallback functional in the meantime.

**Update (same day):** the choice was made by the lead — option (b), see "Resolution" above;
the unconfigured `search_corpus` mock-fallback no longer fabricates results either (it
returns the honest degraded envelope).
