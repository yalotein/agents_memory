# Layer 3: the RAGFlow capability layer

This page describes RAGFlow, the document engine bundled in `ragflow/`, and how
agents-memory uses it. Read it if you work on document storage, search, parsing, or the
RAGFlow MCP server, or if you plan to sync RAGFlow from upstream.

**Status: vendored and present.** The tree holds RAGFlow's REST API, its MCP server and its
`rag/` worker. A few things to know:

- On 2026-09-26 the tree was synced to upstream v0.27.2 (commit `7afd3f2`), so `api/` and
  most of `rag/` are v0.27.2 code.
- That sync replaced the local MCP server. The old 49-tool server (25 `ragflow_*` SDK tools
  plus 24 `ragflow_web_*` tools, including PDF annotations) and its hardening now exist only
  in git history (`git show 6c0ec19:ragflow/mcp/server/server.py`). Today's server is
  upstream's 3-tool server.
- Hardening of RAGFlow's own code-execution features (the sandbox `/run`, ExeSQL, the
  crawler and `code_exec`) is **deferred**; see [Limits and known issues](#limits-and-known-issues).
- The Vue frontend described in some RAGFlow docs is absent; see
  [`component-status.md`](component-status.md).

## What RAGFlow is here

`ragflow/` is a vendored copy of upstream [RAGFlow](https://github.com/infiniflow/ragflow) at
tag **v0.27.2** (see [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md)). In the platform's
three-layer model it is **Layer 3, the capability layer**, which holds the artifacts. It owns
knowledge bases, document parsing, chunking and embedding, retrieval and reranking, and
chat assistants. The rest of the system is designed to reach these capabilities through
RAGFlow's APIs, not by importing RAGFlow's internals.

The rule "memory is not an artifact" ([`overview.md`](overview.md)) applies here: RAGFlow
holds business documents and search, never an agent's reasoning state.

## What RAGFlow provides

- **Datasets (knowledge bases):** create, list, update and delete; upload, parse, chunk and
  index documents.
- **Document parsing:** `deepdoc/parser/` (pdf, docx, excel, html, markdown, json, plus the
  mineru, docling and figure parsers) and `deepdoc/vision/` (OCR and layout). The upstream
  parser code is kept only to make upstream syncs easy; MinerU has not been part of the
  operated platform since 2026-10-04.
- **Retrieval:** chunk-level semantic retrieval and a retrieval test.
- **Chats and chat assistants:** assistant and session management, with streaming
  `POST /chat/completions`.
- **RAGFlow's own agent (canvas) engine:** `ragflow/agent/` plus 30 REST routes in
  `api/apps/restful_apis/agent_api.py`. It is a separate workflow engine with its own
  components, tools and templates. **It is not the agents-memory orchestrator**, which is
  described in [`orchestrator.md`](orchestrator.md).

## Processes and ports

| Process | Entry | Port | Notes |
|---------|-------|------|-------|
| Backend API | `api/ragflow_server.py` (Quart) | **9380** | `api/apps/restful_apis/*` mounted at `/api/v1`; legacy pages at `/v1/*`; port from `conf/service_conf.yaml` |
| Admin | — | 9381 | `admin:` block in service_conf |
| Task executor | `rag/svr/task_executor.py 0 &` | — | background parse, embed and index worker; `rag/` mixes two versions (see [local modifications](#local-modifications-vs-upstream), item 6) |
| **MCP server** | `mcp/server/server.py` | **9382** | streamable HTTP at `/mcp/` (SSE optional); operator-only, never given to member agents |
| Frontend (dev) | `web/` (React+Vite) | 5173 | Vite default (`vite --host`); the Vue app described in `MIGRATION_VUE.md` is not here |
| Infra (compose) | `docker/docker-compose-base.yml` | — | MySQL `rag_flow`, Redis, Elasticsearch/Infinity, MinIO |

MySQL, Redis, Elasticsearch and MinIO are RAGFlow's own data stores. They are separate from
the Postgres `agents_memory` schema that holds agent memory.

## The REST API (v0.27.2)

The REST API is the full surface. The MCP server is a 3-tool proxy over part of it.

- `api/apps/sdk/*` is gone. v0.27.2 registers every `api/apps/restful_apis/*` module under
  `/api/v1` automatically (a glob plus the `register_page` loop in `api/apps/__init__.py`),
  plus legacy routes in `api/apps/backward_compat.py`. `api/frontend.py` no longer exists.
- Main route groups, all under `/api/v1`:
  - **datasets:** `dataset_api.py`, including `POST /datasets/<id>/embedding/check`
    (`dataset_api.py:1367`)
  - **documents:** `document_api.py`: `POST /documents/upload` as multipart or with `?url=`
    (`document_api.py:122`), upload into a dataset, parse and stop parsing
  - **chunks:** `chunk_api.py`, including `POST /retrieval` (`chunk_api.py:335`)
  - **chats and sessions:** `chat_api.py`, including streaming `POST /chat/completions`
    (`chat_api.py:1259`)
  - **RAGFlow's own agent engine:** `agent_api.py` (30 routes)
  - **file manager and file versions:** `file_api.py`, `file_commit_api.py`,
    `file2document_api.py`
  - **connectors:** `connector_api.py`: Google Drive, Gmail and Box OAuth
  - **RAGFlow's own Memory API:** `memory_api.py` (12 routes: `/memories`, `/messages`,
    search). This is RAGFlow's memory feature. It is unrelated to the agents-memory
    investigation memory.

## The MCP server

`ragflow/mcp/server/server.py` (about 840 lines) is upstream v0.27.2's server. It registers
**exactly 3 tools** (`server.py:546-620`), each a thin async HTTP proxy to `/api/v1`:

| Tool | Endpoint | Notes |
|------|----------|-------|
| `ragflow_retrieval` | `POST /api/v1/retrieval` | empty `dataset_ids` means **all** datasets the key can see |
| `ragflow_list_datasets` | `GET /api/v1/datasets` | |
| `ragflow_list_chats` | `GET /api/v1/chats` | |

- Tool descriptions are fixed text: `list_tools` makes no upstream call, so a client that
  only lists tools learns no dataset or chat names. This is a local change; see
  [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md).
- `ragflow_retrieval` takes `question`, `dataset_ids`, `document_ids`, `top_k` (how many
  results, default 5) and `similarity_threshold`. Errors come back as plain text with
  `isError: true`.
- **It is for operators only.** The server uses the deployment's RAGFlow service key and
  does no agents-memory membership check. Members search documents through the
  agents-memory `search_documents` tool instead.

Everything else the old 49-tool server offered was **lost in the v0.27.2 sync**: dataset
management, upload, parse and stop, chunk management, download, chat assistants and
sessions, `ragflow_sessions_ask`, and the whole `ragflow_web_*` family including PDF
annotations. It can be recovered from git history
(`git show 6c0ec19:ragflow/mcp/server/server.py`: 3,478 lines, 49 tools). Whether to restore
or replace it is still an open follow-up of the 2026-09-27 audit
([`docs/plans/2026-09-27-ragflow-shared-memory-audit.md`](../plans/2026-09-27-ragflow-shared-memory-audit.md)).
Until that is decided, the 3-tool server is the only supported MCP server.

The server has two run modes (`LaunchMode`, `server.py:39-40`):

- **`self-host`:** one tenant and a fixed `--api-key` (for example `ragflow-mcp-test-token`).
- **`host`:** several tenants, each request bringing its own Bearer token. `AuthMiddleware`
  (`server.py:629-651`) answers 401 to requests to `/mcp`, `/sse` or `/messages/` that have
  no token.

Start it from `ragflow/`:

```bash
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 --host 127.0.0.1 --port 9382 \
  --mode self-host --api-key ragflow-mcp-test-token
```

The server then listens on `127.0.0.1:9382` and proxies to the RAGFlow API on `:9380`.

## RAGFlow's team model (not used)

Upstream RAGFlow has its own team model. **agents-memory does not use it.**

- `User`, `Tenant` and `UserTenant` are in `api/db/db_models.py:1095-1183`. `UserTenantRole`
  is `owner`, `admin`, `normal` or `invite`, and `invited_by` records the inviter
  (`api/db/__init__.py:23-28`, `db_models.py:1175`).
- `TenantPermission.ME` and `TEAM` are in `api/db/__init__.py:30-32`;
  `Knowledgebase.permission` defaults to `'me'` (`db_models.py:1270`).
- A user sees their own datasets plus the `team`-permission datasets of **any tenant they
  belong to** (`api/db/services/knowledgebase_service.py::_visibility_and_status_filter` and
  `.accessible`).
- Team management routes are in `api/apps/restful_apis/tenant_api.py` (list, add and remove
  tenant users; list and patch tenants; routes at lines 41-167). They use RAGFlow session
  auth and are **not exposed through the MCP server**.

Nothing maps agents-memory accounts or teams onto RAGFlow `UserTenant` roles or team
permissions. Sharing memory through RAGFlow teams would need that bridge to be built.

## Per-workspace tenants

In RAGFlow, a *tenant* is a private space with its own datasets, documents and model
settings. Since 0.3.0 every agents-memory workspace, personal or team, gets its own RAGFlow
user and tenant:

- A provisioner superuser creates them on RAGFlow's loopback admin server
  (`agents_memory/memory/ragflow_tenants.py`).
- The tenant's API token is sealed (encrypted) in `agents_memory.ragflow_tenants`.
- The platform's document, annotation and agent-retrieval calls, and every request the
  gateway forwards, use that workspace token.
- The RAGFlow service key (`RAGFLOW_API_KEY`) is used by the platform only for the hidden
  memory datasets. The gateway never receives it.
- A workspace whose tenant is not `active` answers `WORKSPACE_PREPARING`.
- The provisioned tenants join no RAGFlow team, so the `UserTenant` model above stays
  unused.

Route-level detail: [`ragflow-workspace-route-audit.md`](ragflow-workspace-route-audit.md#native-mode).
Operator guide: [RAGFlow tenants](../usage/ragflow-tenants.md).

## How it connects

**Design:** the orchestrator (Layer 2) calls RAGFlow through MCP and gives the agent
bounded results; it does not wrap RAGFlow's REST API again.

**What this checkout does:**

- The optional model-backed agent mode searches the workspace's documents, and can make a
  few more read-only `ragflow_retrieval` searches. Both go through `repo.search_corpus` on
  the workspace index with the workspace token (`for_scope`), not through RAGFlow MCP, which
  stays operator-only. The model supplies only a question: it cannot choose datasets, list
  datasets or chats, or change anything.
- The acceptance suite's `assistant` scenario is the live check. The full designed agent
  workflow is still partial.
- The default agent mode recalls and saves agent memory directly in Postgres.
- By design, artifacts that agents produce are pushed **back** into RAGFlow datasets
  (`artifacts/<tenant_id>/<user_id>`) and referenced from `interaction_events.artifact_ref`.

See [`component-status.md`](component-status.md), [`orchestrator.md`](orchestrator.md) and
[`memory-and-persistence.md`](memory-and-persistence.md).

## Local modifications vs upstream

1. **`ragflow_web_*` MCP tools, including PDF annotations: removed by the 2026-09-26 sync.**
   They were a local addition to the old server, which now exists only in git history
   (`6c0ec19`). See [The MCP server](#the-mcp-server).
2. **Serving the frontend from the backend: gone.** `api/frontend.py` does not exist in
   v0.27.2, so the `RAGFLOW_SERVE_FRONTEND` option described in older docs is not in this
   tree.
3. **Longer model timeout: environment override only.** `rag/llm/chat_model.py` reads
   `LLM_TIMEOUT_SECONDS` (upstream, default **600**). The default bump from 600 to 1800
   described in `TIMEOUT_CONFIG_CHANGES.md` was never applied. Set the variable yourself if
   remote model or embedding APIs are slow.
4. **Vue migration: documented, not applied.** `MIGRATION_VUE.md` and `LEGACY_NEXT.md`
   (project-only files, see `ragflow/UPSTREAM.md`) describe a move from React to Vue 3. The
   tree still ships upstream's React+Vite `web/` and has no `knowledge/`.
5. **Secrets come from a render step, not from edited config.**
   `scripts/render_ragflow_conf.py` writes `ragflow/conf/local.service_conf.yaml`
   (git-ignored) from `secrets.env` after `scripts/secrets.sh` exports it. It copies whole
   config sections, because RAGFlow merges only top-level keys, and it never prints secret
   values. `conf/service_conf.yaml` stays at the upstream default.
6. **`rag/` mixes two versions.** The v0.21.1 vendor pass (`d056dd2`, add-only) was followed
   by the v0.27.2 sync, which rewrote most but not all of `rag/` (169 of the 193
   `rag/**/*.py` files at sync time). A few files still date from v0.21.1. The sync also
   added the top-level `ragflow/common/` package that v0.21.1 lacked. Whether `rag/` and
   `api/` work together across this mix is not verified.
7. **Hardening of the old MCP server: replaced by the sync.** The old 49-tool server had
   local fixes: file reads limited to an allowlist, gated destructive tools, debug off by
   default, request timeouts and safe host auth. The current 3-tool server has **no
   destructive tools and no local-file upload paths**, so those fixes have nothing to
   attach to. If the 49-tool server is restored from history, the fixes must be applied
   again.

## Limits and known issues

- `rag/` is present, but the task executor and live parsing and retrieval have not been
  verified end-to-end in this checkout as a whole. The mixed v0.21.1/v0.27.2 `rag/` tree
  makes the `rag/` to `api/` boundary a real risk (see item 6 above).
- **The embedding-bind error is resolved.** `Fail to bind embedding model: 'NoneType' object
  is not iterable` (recorded in `ragflow/todo.md:230-240`; raised in
  `rag/svr/task_executor.py:1493-1506`) broke parsing and retrieval. The cause was a tenant
  with no default embedding model. The fix, made on 2026-09-27 without changing vendored
  code, is to register an embedding model and set it as the tenant default through RAGFlow's
  REST API. [RAGFlow live tests](../usage/ragflow-live-tests.md) shows the steps; the
  per-workspace tenant provisioning sets a model profile for each new tenant.
- `ragflow/todo.md` still points at `ragflow/mcp_test/*` records. The sync **deleted
  `mcp_test/`**, so those links are dead, and the tool results recorded there describe the
  removed 49-tool server.
- PPTX parsing can crash on Linux without ICU. Workaround:
  `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`.
- **Code-execution features are not hardened.** Hardening RAGFlow's sandbox `/run`, ExeSQL,
  the crawler and `code_exec` is deferred until each feature's exposure is mapped and an
  exception for changing vendored security code is signed off. No RAGFlow execution code has
  been patched. Treat those features as unhardened. The plan is item P4 of
  [`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../plans/2026-06-17-fix-and-improve-roadmap.md).
