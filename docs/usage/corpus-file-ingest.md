# Document tools for agents: upload, parse and search

This page is for people who connect an AI agent to agents-memory and want the agent to add
documents to a workspace and search them. It describes the four document tools, the
settings they need, what each one returns, and how to try them against a live RAGFlow.

A few terms first:

- A *workspace* is where documents and memories live. Everyone has a personal workspace,
  and each team has one.
- The *corpus* is the set of documents in a workspace. RAGFlow stores, parses and searches
  them.
- A *dataset* is a named collection of documents in RAGFlow. Each workspace has a default
  dataset and may have more named ones; see
  [Datasets](workspaces-and-annotations.md#datasets).
- *Parsing* splits a document into *chunks*, small passages that can be searched.

## Where the tools live

The tools are `upload_document`, `parse_document`, `list_documents` and
`search_documents`. They are part of the platform's **own** MCP server,
`agents_memory/memory/server.py`, next to the memory tools. Start that server over stdio with
`am mcp serve` (`python -m agents_memory.memory mcp serve`). The document tools are registered
in `agents_memory/memory/server_tools_documents.py`.

They are **not** part of the vendored RAGFlow MCP server on `:9382`. That server is
upstream's retrieval-only server with three tools (`ragflow_retrieval`,
`ragflow_list_datasets`, `ragflow_list_chats`) and no way to upload files. The document
tools here are a thin layer over RAGFlow's `/api/v1/datasets/{id}/documents` REST API. Why
this design was chosen is recorded in
[`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md).

## Configuration

| Env var | Required | Purpose |
|---|---|---|
| `RAGFLOW_API_KEY` | yes | Server-side RAGFlow API key (the same one `search_documents` uses). Unset → every document tool answers with a `RAGFLOW_UNCONFIGURED` warning and empty results. |
| `RAGFLOW_BASE_URL` | no | RAGFlow base URL. `RagflowIndex.from_env` falls back to `RAGFLOW_API_URL`, then `http://localhost:9380`; `scripts/secrets.sh` sets `http://127.0.0.1:9380`. |
| `RAGFLOW_DATASET_PREFIX` | no | Prefix of each workspace's default dataset name, `<prefix>::<workspace id>` (default `agent-memory`). Memory datasets use the same prefix. |

### How a tool picks its dataset

The server picks the dataset; the agent cannot point a tool at another workspace's data.

- The workspace comes from `workspace_id`. If you leave it out, the caller's personal
  workspace is used. A team workspace requires that the caller is a current member.
- Each workspace has its own RAGFlow tenant, so its datasets live in its own private
  space inside RAGFlow. See [RAGFlow tenants](ragflow-tenants.md#ragflow-tenants).
- Every tool takes an optional `dataset_id`. It must be one of the workspace's datasets, as
  listed by `list_workspaces`. Any other id answers `NOT_FOUND` with
  `details.object = "dataset"`.
- Without `dataset_id`, `upload_document` uses the workspace's default dataset and creates
  it on first use. `list_documents` and `search_documents` cover every dataset of the
  workspace. `parse_document` uses the workspace's only dataset, or looks the document up
  when the workspace has several.

All document tools reach RAGFlow through the one `httpx.Client` that `RagflowIndex` holds.
There is no `ragflow_sdk` path. `search_documents` drops memory projections (documents
carrying `wedge_tenant`/`event_id` metadata), so only uploaded files come back.

## Tool contracts

The access key comes from the connection (`AGENTS_MEMORY_API_KEY` or the bearer token),
never from a tool argument.

Each tool returns its success shape, with a `warnings` list when it could not do the work:
`{"warnings": [{"code": "RAGFLOW_UNCONFIGURED", "message": "...", "message_zh": "...",
"details": {}}]}`, with empty results and nothing stored. The tool says it could not do the
work instead of inventing results, so **check `warnings` before you read an empty answer as
"nothing there"**. A workspace the caller is not a member of returns the closed
`WORKSPACE_NOT_AVAILABLE` (404) envelope instead. No path ever fabricates results.

### `upload_document` — put a file into the corpus

```
upload_document(filename: str,
                content: str | None = None,        # utf-8 text (md/txt/code)
                content_base64: str | None = None, # binary bodies (PDF/DOCX/…)
                dataset_id: str | None = None,
                workspace_id: str | None = None)
```

Pass exactly one of `content` or `content_base64`. Both, neither, or invalid base64 each
answer `VALIDATION_ERROR`. RAGFlow picks the parser from the `filename` suffix.

Upload **never parses**. The document lands with `run: "UNSTART"`. Call `parse_document`
next.

Success: `{"filename": ..., "dataset_id": ..., "document": {"document_id", "name", "run",
"chunk_count", "dataset_id"}}`.

### `parse_document` — trigger parsing and wait (bounded) for chunks

```
parse_document(document_id: str,
               dataset_id: str | None = None,
               workspace_id: str | None = None)
```

This starts the RAGFlow parse task (`POST /datasets/{id}/documents/parse`). Then it checks
the document status about every 0.5 s, for at most about 30 s. The result is
`{"dataset_id", "document_id", "run", "chunk_count", "progress_msg"}` and reports the
status it **observed**:

| `run` | Meaning | What to do |
|---|---|---|
| `"DONE"` | Chunks exist (see `chunk_count`). | The file is now searchable with `search_documents`. |
| `"FAIL"` | The parse failed. `progress_msg` carries the parser error, such as the embedding-bind failure. | Fix the cause and call again. A failed document re-parses from scratch. |
| `"RUNNING"` | The 30 s wait ran out while parsing. | Check later with `list_documents`. Do **not** call `parse_document` again just to wait: a re-parse restarts the task. |

### `list_documents` — list documents + parse status

```
list_documents(offset: int = 0,
               limit: int = 30,
               dataset_id: str | None = None,
               workspace_id: str | None = None)
```

`offset` must be 0 or more and `limit` 1 or more; otherwise the answer is
`VALIDATION_ERROR`.

Success: `{"dataset_id", "total", "documents": [{"document_id", "name", "run",
"chunk_count", "progress_msg", "dataset_id"}]}`. The top-level `dataset_id` is the
workspace's default dataset (or the one you passed); each document carries its own
`dataset_id`. Use it to find a `document_id` or to see why a parse failed.

### `search_documents` — search the workspace's documents

```
search_documents(query: str,
                 top_k: int = 5,
                 document_ids: list[str] | None = None,
                 dataset_id: str | None = None,
                 workspace_id: str | None = None)
```

`query` must be 1 to 2000 characters and `top_k` 1 to 20; otherwise the answer is
`VALIDATION_ERROR`. `document_ids` narrows the search to those documents.

Success: `{"query", "source": "ragflow_corpus", "results": [{"rank", "source_ref",
"document_id", "dataset_id", "snippet", "score"}]}`. `source_ref` is the file name and
`snippet` is at most 400 characters. A search never creates a dataset; a workspace with no
documents returns an empty `results` list, and so does a search that could not reach the index:
only `warnings` tells the two apart.

## When the index cannot be reached (all four tools)

The call keeps its success shape and carries a `warnings` entry that says why. What could not
be done was not done: a search has empty `results`, an upload stores nothing. The entry's
`code` is one of:

| Condition | `warnings[].code` |
|---|---|
| `RAGFLOW_API_KEY` unset (the index is a no-op) | `RAGFLOW_UNCONFIGURED` |
| the workspace's RAGFlow tenant is still being prepared (`list_documents`, `search_documents`) | `WORKSPACE_PREPARING` |
| the workspace's dataset cannot be resolved (the index is live) | `DATASET_UNAVAILABLE` |
| a RAGFlow call failed (an HTTP or RAGFlow error) | `RAGFLOW_UNAVAILABLE` |

Each entry also carries the catalog's English and Chinese `message`. The detail of a failed
call is in the server log.

Some failures are closed errors, not warnings:

- A workspace the caller cannot use answers the closed `WORKSPACE_NOT_AVAILABLE` 404
  envelope. RAGFlow is never touched for it.
- An upload or parse while the workspace's tenant is being prepared answers
  `WORKSPACE_PREPARING` (503). Try again shortly.
- If the `agents_memory` store is down, the key lookup fails first. The tool returns the
  closed `STORE_UNAVAILABLE` envelope and never touches RAGFlow under an unverified
  identity.

## Try it against a live RAGFlow

Unit and contract tests cover these tools without a live RAGFlow:
`tests/extensions/test_ragflow_index_corpus.py`, `agents_memory/memory/test_server_corpus.py`,
`agents_memory/memory/test_server_corpus_binding.py`,
`agents_memory/memory/test_server_corpus_teams.py` and
`agents_memory/memory/test_server_corpus_tenants.py` (mocked RAGFlow HTTP or a stub index).
The live acceptance suite's `documents` and `datasets` scenarios run the same path for real
([acceptance.md](acceptance.md)).

To try it by hand:

1. Run `source scripts/secrets.sh` and export a working `RAGFLOW_API_KEY`. You do not need
   a dataset variable: each workspace's dataset is resolved on the server, and created on
   first upload.
2. Start the server with `am mcp serve` (stdio MCP), with `AGENTS_MEMORY_DSN` set.
3. Call `upload_document` with the filename `what_is_agents_memory.md` and, as `content`
   (utf-8), the sample text of that name in `scripts/seed_demo_data.py`. Expect a
   document with `run: "UNSTART"` and the workspace's default `dataset_id`.
4. Call `parse_document` with the returned `document_id`. Expect `run: "DONE"` and
   `chunk_count > 0`.
5. Call `search_documents` with a phrase from that text. Expect a real `ragflow_corpus`
   hit.
6. Call `list_documents`. The uploaded file shows `run: "DONE"`.
7. Check isolation: call any document tool with a `workspace_id` the caller is not a member
   of. Expect the closed `WORKSPACE_NOT_AVAILABLE` envelope, and nothing touched in
   RAGFlow.

## Related

- [`../architecture/component-status.md`](../architecture/component-status.md): the MCP
  rows, and drift item 10 on the RAGFlow v0.27.2 sync.
- [`../changelogs/2026-09-27-corpus-file-ingest-tools.md`](../changelogs/2026-09-27-corpus-file-ingest-tools.md):
  what was first built, and its test evidence.
- [`../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md`](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md):
  why the tools live on the platform's server and not in the vendored RAGFlow MCP server.
