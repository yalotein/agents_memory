## 2026-01-28 MCP Integration Test Report

### Summary

- **Backend**: RAGFlow HTTP server reachable at `http://127.0.0.1:9380`
- **MCP server**: streamable-http endpoint used (`/mcp`)
- **Result**: **Partial pass** (tool discovery + dataset/doc creation works), **parse pipeline fails** due to embedding binding error in task executor.

### Test commands (reproducible)

Start MCP server (self-host, streamable-http only):

```bash
python mcp/server/server.py \
  --base-url http://127.0.0.1:9380 \
  --host 127.0.0.1 \
  --port 9382 \
  --mode self-host \
  --api-key <ragflow_api_key> \
  --no-transport-sse-enabled
```

Run integration test:

```bash
RAGFLOW_MCP_URL="http://127.0.0.1:9382/mcp/" python mcp/client/integration_test.py
```

### Tools under test

Required tools from `mcp/client/integration_test.py`:

- `ragflow_create_dataset`
- `ragflow_list_datasets`
- `ragflow_list_documents`
- `ragflow_upload_documents`
- `ragflow_parse_documents`
- `ragflow_list_chunks`
- `ragflow_retrieval`
- `ragflow_download_document`

### Observed results (from test runs)

#### 1) Tool discovery

- **PASS**: `list_tools` returned all required tools.

#### 2) Dataset creation (`ragflow_create_dataset`)

- **PASS**: dataset created successfully (dataset_id printed by integration test).

#### 3) Document upload (`ragflow_upload_documents`)

- **PASS**: document uploaded successfully (document_id printed by integration test).

#### 4) Parse start / status (`ragflow_parse_documents` + `ragflow_list_documents`)

- **FAIL (Run #1)**: calling `ragflow_parse_documents` immediately after upload returned:
  - `"Can't parse document that is currently being processed"`
  - Root cause: RAGFlow upload endpoint may auto-start parsing when `run` is not set.

- **FAIL (Run #2)**: integration test detected parsing already running, waited for DONE, but got:
  - `last_state=FAIL` after timeout window
  - The task executor error (from your backend log snippet):
    - **Fail to bind embedding model**: `'NoneType' object is not iterable`
    - Stack indicates embedding call returned `res.data = None`, leading to iteration failure.

#### 5) Chunks / retrieval / download

- **NOT REACHED**: because parsing did not reach `DONE`, the test exits before chunk listing/retrieval.

### Additional verification: Tool Matrix (per-tool)

To avoid “only E2E” visibility, we also ran a per-tool matrix test that calls tools one-by-one and records PASS/FAIL.

- Report:
  - `ragflow/mcp_test/2026-01-28_tool_matrix.md`
  - `ragflow/mcp_test/2026-01-28_tool_matrix.json`

Key outcome:

- **PASS**: list_datasets / create_dataset / update_dataset / list_documents / upload_documents / download_document / parse_documents (start) / stop_parsing / list_chunks (empty)
- **FAIL**:
  - `ragflow_add_chunk`: embedding encode error (`'NoneType' object is not iterable`)
  - `ragflow_retrieval`: backend error when embeddings/chunks are not ready (previously surfaced as TypeError)
  - destructive tools: expected disabled

### MCP improvements applied after initial run

- `ragflow_download_document`: fixed embedded blob response to include required `uri` field (MCP `ResourceContents` contract).
- `ragflow_retrieval`: added fail-fast preflight: if all target datasets have `chunk_count=0`, return a clear actionable error
  instead of propagating backend TypeError noise.

See updated tool-matrix run: `ragflow/mcp_test/2026-01-29_tool_matrix.md`.

### Current blockers

- **Blocker A (primary)**: RAGFlow parsing pipeline fails due to embedding model binding/response error.
  - Evidence: task_executor shows `TypeError: 'NoneType' object is not iterable` in embedding encode path.
  - This must be fixed before MCP end-to-end tests can pass (upload→parse→chunks→retrieval).

### Immediate follow-ups (next run expectations)

- After embedding issue is fixed, rerun the same command and expect:
  - `ragflow_list_documents` run state becomes `DONE`
  - `ragflow_list_chunks` returns `total > 0`
  - `ragflow_retrieval` returns non-empty chunks
  - `ragflow_download_document` returns an embedded blob

