# Corpus file ingest — the agent-facing upload → parse → chunks path

The 2026-09-26 v0.27.2 sync replaced the vendored RAGFlow MCP server's 49 local tools with
upstream's 3 retrieval-only tools, which removed the only agent-reachable **file ingest**
verbs. Decision (option (b),
[`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md)):
keep upstream's 3-tool server untouched and add a thin local layer over RAGFlow's
`/api/v1/datasets/{id}/documents` REST surface on the platform's **own** MCP server
(`extensions/memory/server.py`, served by `am mcp serve` (`python -m extensions.memory mcp serve`) over stdio; the
corpus tools register from `extensions/memory/server_tools_documents.py`).

These tools live next to the memory verbs — they are **not** part of the vendored RAGFlow
MCP server on `:9382`.

## Configuration

| Env var | Required | Purpose |
|---|---|---|
| `RAGFLOW_API_KEY` | yes | Server-side RAGFlow API key (the same one `search_corpus` uses). Unset → every corpus tool returns the honest degraded envelope. |
| `RAGFLOW_BASE_URL` | no | RAGFlow base URL; default `http://127.0.0.1:9380` (via `RagflowIndex.from_env`). |
| `RAGFLOW_DATASET_PREFIX` | no | Names the per-tenant corpus dataset (`<prefix>::<tenant>`, default `agent-memory`); same convention the wedge write-through index uses. |

Rules:

- **Tenant↔dataset binding (gap 3, resolved 2026-09-27).** The corpus tools
  resolve the target dataset **server-side from the authenticated identity**,
  via `RagflowIndex.ensure_dataset(tenant)` — the same per-tenant convention
  `upsert_memory` follows. There is no env-configured corpus dataset and no
  way to point a tool at another tenant's dataset: a caller-supplied
  `dataset_id` is honored only when it matches the identity's resolved tenant
  dataset; any other id returns the closed `NOT_FOUND` envelope (the repo's
  ownership-404 shape) and is never probed against RAGFlow, so it leaks
  nothing. An omitted (or empty) `dataset_id` simply resolves to the
  identity's own tenant dataset.
- The corpus tools and `search_corpus` speak to RAGFlow through the one `httpx.Client`
  that `RagflowIndex` holds; there is no `ragflow_sdk` path. `search_corpus` drops memory
  projections (documents carrying `wedge_tenant`/`event_id` metadata), so only uploaded
  files come back.

## Tool contracts

All three take the usual `api_key` argument (else `AGENTS_MEMORY_API_KEY`) and return
either the success shape or `{"degraded": true, "reason": ...}` — the same honest-degraded
contract as `search_corpus`. A `dataset_id` that does not match the identity's bound
tenant dataset returns the closed `NOT_FOUND` envelope instead (see *Configuration*).
No path ever fabricates results.

### `corpus_upload` — put a file into the corpus

```
corpus_upload(filename: str,
              content: str | None = None,        # utf-8 text (md/txt/code)
              content_base64: str | None = None, # binary bodies (PDF/DOCX/…)
              dataset_id: str | None = None,
              api_key: str | None = None)
```

Exactly one of `content` / `content_base64` is required (both → `VALIDATION_ERROR`,
neither → `VALIDATION_ERROR`, invalid base64 → `VALIDATION_ERROR`). RAGFlow picks the
parser from the `filename` suffix. Upload **never parses** — the document lands with
`run: "UNSTART"`.

Success: `{"filename": ..., "dataset_id": ..., "document": {"document_id", "name", "run",
"chunk_count", "dataset_id"}}`.

### `corpus_parse` — trigger parsing and wait (bounded) for chunks

```
corpus_parse(document_id: str,
             dataset_id: str | None = None,
             api_key: str | None = None)
```

Triggers the RAGFlow parse task (`POST /datasets/{id}/documents/parse`), then polls the
document status with the same bounded discipline as `RagflowIndex.upsert_memory`
(~0.5 s interval, ~30 s cap). The result reports the **observed** status:

- `run: "DONE"` (+ `chunk_count`) — chunks exist; the file is retrievable via
  `search_corpus`.
- `run: "FAIL"` (+ `progress_msg`) — the parse failed; the message carries the parser
  error (e.g. the embedding-bind failure). Fix the cause and call again — a FAILED
  document re-parses from scratch.
- `run: "RUNNING"` — the bounded poll expired while parsing; check later with
  `corpus_documents` (do **not** blindly re-trigger: re-parse restarts the task).

### `corpus_documents` — list documents + parse status

```
corpus_documents(dataset_id: str | None = None,
                 page: int = 1,
                 page_size: int = 30,
                 api_key: str | None = None)
```

Success: `{"dataset_id", "total", "documents": [{"document_id", "name", "run",
"chunk_count", "progress_msg"}]}` — the operator view for finding `document_id`s and
diagnosing FAILED parses.

## Degraded behavior (all three tools)

| Condition | `reason` prefix |
|---|---|
| `RAGFLOW_API_KEY` unset (index is no-op) | `ragflow_not_configured: …` |
| tenant dataset unresolvable (index live, resolution degraded) | `ragflow_dataset_unavailable: …` |
| RAGFlow call failed (HTTP/RAGFlow error) | `ragflow_upload_failed` / `ragflow_parse_failed` / `ragflow_list_failed` (detail in server logs) |

A foreign or unknown `dataset_id` is **not** degraded — it is the closed
`NOT_FOUND` ownership-404 envelope, and the RAGFlow seam is never touched with it.

A dead `agents_memory` store fails closed before any of this: the key lookup raises, so
the tool returns the closed `STORE_UNAVAILABLE` envelope and never touches RAGFlow
under an unverified identity.

## Exercising the live path (lead integration run)

Unit/contract level is proven by `tests/extensions/test_ragflow_index_corpus.py`,
`extensions/memory/test_server_corpus.py`, and
`extensions/memory/test_server_corpus_binding.py` (mocked RAGFlow HTTP / stub index).
Once the embedding-bind fix (stream A of the umbrella plan) is green, the live run is:

1. `source scripts/secrets.sh` and export a working `RAGFLOW_API_KEY`. No corpus
   dataset env var is needed — each identity's dataset is resolved (and created
   on first use) as `<RAGFLOW_DATASET_PREFIX>::<tenant>` server-side.
2. Start the server: `am mcp serve` (stdio MCP), with
   `AGENTS_MEMORY_DSN` set.
3. `corpus_upload` the fixture `what_is_agents_memory.md` (as `content`, utf-8) → expect a
   document with `run: "UNSTART"` and `dataset_id` equal to the caller's bound tenant dataset.
4. `corpus_parse` with the returned `document_id` → expect `run: "DONE"` and
   `chunk_count > 0`.
5. `search_corpus` with a phrase from the fixture (optionally repeating the bound
   `dataset_id`) → expect a real `ragflow_corpus` hit (this is the step that
   additionally needs stream A's fix).
6. `corpus_documents` → the uploaded file shows `run: "DONE"`.
7. Cross-tenant probe: call any corpus tool with the *other* identity's dataset id
   (or any unknown id) → expect the closed `NOT_FOUND` envelope and nothing
   touched in RAGFlow under that id.

Record the run in the changelog/issue per the acceptance checks in
[`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md).

## Related

- [`../architecture/component-status.md`](../architecture/component-status.md) — MCP rows
  and drift item 10.
- [`../changelogs/2026-09-27-corpus-file-ingest-tools.md`](../changelogs/2026-09-27-corpus-file-ingest-tools.md)
  — what was built and the test evidence.
- The vendored RAGFlow MCP server on `:9382` remains upstream's 3-tool server
  (`ragflow_retrieval`, `ragflow_list_datasets`, `ragflow_list_chats`).
