# Layer 3 — RAGFlow Capability Layer

> **Status:** 🔌 vendored & ✅ present (MCP server + REST API + vendored `rag/` worker).
> **2026-09-26: the vendored tree was synced to upstream v0.27.2 (commit `7afd3f2`)** — `api/`
> and most of `rag/` are now v0.27.2 code. That sync **replaced the local MCP server**: the
> 49-tool server (25 `ragflow_*` SDK + 24 `ragflow_web_*`, incl. the PDF annotation subsystem)
> and its P3 hardening survive only in git history
> (`git show 6c0ec19:ragflow/mcp/server/server.py`). Today's server is upstream's 3-tool server.
> **P4 RAGFlow exec-surface lockdown (sandbox `/run`, ExeSQL, crawler, `code_exec`) remains
> DEFERRED.** The Vue frontend remains 📐 absent — see [`component-status.md`](component-status.md).

`ragflow/` is a vendored copy of upstream [RAGFlow](https://github.com/infiniflow/ragflow) at tag
**v0.27.2** (per [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md)). In the three-layer model it is
**Layer 3: the capability / Artifact side**. It owns knowledge bases, document
parsing/chunking/embedding, retrieval/reranking, and chat assistants. The rest of the system is
designed to reach these capabilities **through the MCP server** — not by importing RAGFlow
internals.

Per "Memory ≠ Artifact" ([`overview.md`](overview.md)), RAGFlow handles **business documents and
retrieval**, never agent reasoning state.

## What RAGFlow provides

- **Knowledge bases (datasets):** create/list/update/delete; upload, parse, chunk, index documents.
- **Document parsing:** `deepdoc/parser/` (pdf, docx, excel, html, markdown, json, plus mineru /
  docling / figure parsers — upstream code kept only for upstream syncs; MinerU is retired
  from the operated surface since 2026-10-04) and `deepdoc/vision/` (OCR/layout).
- **Retrieval:** chunk-level semantic retrieval + retrieval-test.
- **Conversations / chat assistants:** dialog + session CRUD with streaming `POST /chat/completions`.
- **RAGFlow's own agent/canvas engine** (`ragflow/agent/` + 30 REST routes in
  `api/apps/restful_apis/agent_api.py`): a separate workflow engine with its own components, tools,
  and prebuilt templates. **This is not our orchestrator** — our LangGraph orchestrator (Layer 2) is
  a different thing that *calls* RAGFlow via MCP.

## Service topology

| Process | Entry | Port | Notes |
|---------|-------|------|-------|
| Backend API | `api/ragflow_server.py` (Quart) | **9380** | `api/apps/restful_apis/*` mounted at `/api/v1`; legacy pages at `/v1/*`; port from `conf/service_conf.yaml` |
| Admin | — | 9381 | `admin:` block in service_conf |
| Task executor | `rag/svr/task_executor.py 0 &` | — | async parse/embed/index worker · mixed-version `rag/` tree (see "Local modifications" #6); full worker runtime still unverified |
| **MCP server** | `mcp/server/server.py` | **9382** | streamable-http at `/mcp/` (SSE transport optional); operator-only, never registered for member agents |
| Frontend (dev) | `web/` (React+Vite) | 5173 | Vite default (`vite --host`); the Vue app described in `MIGRATION_VUE.md` isn't here |
| Infra (compose) | `docker/docker-compose-base.yml` | — | MySQL `rag_flow`, Redis, Elasticsearch/Infinity, MinIO |

The infra (MySQL/Redis/ES/MinIO) is RAGFlow's own datastore — **distinct** from the
Postgres `agents_memory` schema that backs *agent memory*.

## The REST API (v0.27.2)

The pre-sync doc described the MCP layer's `ragflow_web_*` tools as the way to reach "the same
data the web UI sees". Post-sync the honest statement is simpler: **the REST API is the full
surface; the MCP server is a 3-endpoint proxy over it.**

- `api/apps/sdk/*` is **gone**. v0.27.2 auto-registers `api/apps/restful_apis/*` at `/api/v1`
  (glob + `register_page` loop in `api/apps/__init__.py:349-377`), plus legacy routes in
  `api/apps/backward_compat.py`. `api/frontend.py` no longer exists.
- Real surface (all under `/api/v1`):
  - **datasets** — `dataset_api.py`, incl. `POST /datasets/<id>/embedding/check`
    (`dataset_api.py:1367`)
  - **documents** — `document_api.py`: `POST /documents/upload` multipart or `?url=`
    (`document_api.py:121`), dataset-scoped upload + parse, parse / stop
  - **chunks** — `chunk_api.py`, incl. `POST /retrieval` (`chunk_api.py:335`)
  - **chats / sessions** — `chat_api.py`, incl. streaming `POST /chat/completions`
    (`chat_api.py:1240`)
  - **RAGFlow's own agent engine** — `agent_api.py` (30 routes)
  - **files manager + file-commit versioning** — `file_api.py`, `file_commit_api.py`,
    `file2document_api.py`
  - **connectors** — `connector_api.py`: Google Drive / Gmail / Box OAuth
  - **native Memory API (new in this tree)** — `memory_api.py` (12 routes: `/memories`,
    `/messages`, search). This is RAGFlow's own memory-store feature — unrelated to the
    agents_memory investigation memory in Layer 1/2.

## The MCP server — the integration seam

`ragflow/mcp/server/server.py` (~840 lines) is upstream v0.27.2's server, registering **exactly
3 tools** (`server.py:546-620`) — thin async HTTP proxies to `/api/v1`:

| Tool | Endpoint | Notes |
|------|----------|-------|
| `ragflow_retrieval` | `POST /api/v1/retrieval` | empty `dataset_ids` auto-resolves to **all** accessible datasets |
| `ragflow_list_datasets` | `GET /api/v1/datasets` | |
| `ragflow_list_chats` | `GET /api/v1/chats` | |

Tool descriptions are static: `list_tools` makes no upstream call, so no dataset or chat name
reaches a client that only lists tools (local modification, see [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md)).
`ragflow_retrieval` takes `question`, `dataset_ids`, `document_ids`, `top_k` (result count,
default 5) and `similarity_threshold`; errors return as plain text with `isError: true`.
The server authenticates with the deployment's RAGFlow service key and performs no agents-memory
membership check, so it is an **operator-only** connection; members use agents-memory
`search_documents`. Everything else — dataset CRUD, upload/parse/stop, chunk CRUD,
download, chat-assistant + session lifecycle, `ragflow_sessions_ask`, and the whole `ragflow_web_*`
family incl. PDF annotations — was **lost in the v0.27.2 sync** and is recoverable from git
history (`git show 6c0ec19:ragflow/mcp/server/server.py`: 3,478 lines, 49 tools). Restore-vs-replace
is an open follow-up of the 2026-09-27 audit
([`docs/plans/2026-09-27-ragflow-shared-memory-audit.md`](../plans/2026-09-27-ragflow-shared-memory-audit.md));
until a decision lands, treat the 3-tool server as the only supported seam.

Two run modes (`LaunchMode`, `server.py:39-40`):
- **`self-host`** — single tenant, a fixed `--api-key` (e.g. `ragflow-mcp-test-token`).
- **`host`** — multi-tenant; per-request Bearer token, enforced by `AuthMiddleware`
  (`server.py:629-651`): requests to `/mcp`, `/sse`, `/messages/` without a token get a 401.

Start it:
```bash
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 --host 127.0.0.1 --port 9382 \
  --mode self-host --api-key ragflow-mcp-test-token
```

## Team & sharing model (relevant to shared-memory plans)

RAGFlow upstream ships a real team model — **unused by the agents_memory auth seam today**:

- `User` / `Tenant` / `UserTenant` in `api/db/db_models.py:1095-1183`; `UserTenantRole` =
  `owner` / `admin` / `normal` / `invite`, plus `invited_by` (`api/db/__init__.py:23-28`,
  `db_models.py:1175`).
- `TenantPermission.ME` / `TEAM` (`api/db/__init__.py:30-32`); `Knowledgebase.permission`
  defaults to `'me'` (`db_models.py:1270`).
- Visibility = own KBs + `team`-permission KBs of **any tenant the user belongs to**
  (`api/db/services/knowledgebase_service.py::_visibility_and_status_filter` / `.accessible`).
- Team-management REST lives in `api/apps/restful_apis/tenant_api.py` (list/add/remove tenant
  users, list/patch tenants; routes at lines 41-167) with **session/JWT auth — not exposed via
  the MCP server at all**.

**Plainly stated:** this team model is **not connected** to the agents_memory auth seam.
The seam maps one native account → one personal tenant (personal keys carry
`tenant=user`); no code maps agents-memory accounts onto RAGFlow `UserTenant` roles or team
permissions. Team-shared memory *through RAGFlow* would require building that bridge.

## Per-workspace tenants (ARCH-02)

Since 0.3.0 (rescue P10) each agents-memory workspace, personal or team, gets its own RAGFlow
user and tenant, created by a provisioner superuser on the loopback admin server
(`extensions/memory/ragflow_tenants.py`). The tenant's API token is sealed in
`agents_memory.ragflow_tenants`. Document, annotation and agent-retrieval calls from the
platform and every gateway forward use that token; the RAGFlow service key (`RAGFLOW_API_KEY`) is
used by the platform for the hidden memory datasets only, and the gateway never receives it
(P10-12). A workspace whose tenant is not `active` answers `WORKSPACE_PREPARING`. The provisioned
tenants join no RAGFlow team, so the `UserTenant` model above stays unused. Route-level detail:
[`ragflow-workspace-route-audit.md`](ragflow-workspace-route-audit.md#native-mode).

## Local modifications vs upstream

1. **`ragflow_web_*` MCP tools incl. PDF annotations — REMOVED by the 2026-09-26 sync.** They
   were a local addition on the pre-sync server; that entire server now exists only in git history
   (`6c0ec19`). See "The MCP server" above.
2. **Optional backend hosting of the frontend — GONE.** `api/frontend.py` no longer exists in
   v0.27.2; the `RAGFLOW_SERVE_FRONTEND` SPA hosting described in older docs is not in this tree.
3. **Extended LLM timeout — env override only; default-bump never applied.** `rag/llm/chat_model.py`
   honors `LM_TIMEOUT_SECONDS` (upstream, default **600**); the 600 → 1800 default bump described
   in `TIMEOUT_CONFIG_CHANGES.md` is **not** in the file. Export the env var explicitly to survive
   slow remote LLM/embedding APIs.
4. **Vue migration (documented, not applied)** — `MIGRATION_VUE.md` / `LEGACY_NEXT.md`
   (project-only files per `ragflow/UPSTREAM.md`) describe a React → Vue 3 move. The tree still
   ships upstream React+Vite `web/` and has no `knowledge/`.
5. **Secrets via render step, not edited config.** `scripts/render_ragflow_conf.py` renders
   `ragflow/conf/local.service_conf.yaml` (git-ignored) from `secrets.env` after
   `scripts/secrets.sh` exports it, copying whole config sections to stay safe under RAGFlow's
   shallow top-level merge; it never prints secret values. `conf/service_conf.yaml` stays
   upstream-default.
6. **`rag/` is a mixed-version tree.** The v0.21.1 vendor pass (`d056dd2`, additive, no
   overwrites) was followed by the v0.27.2 sync, which rewrote most — not all — of `rag/`
   (169 of 193 `rag/**/*.py` files); a residual minority still dates from the v0.21.1 pass. The
   sync did add the top-level `ragflow/common/` package that v0.21.1 lacked. The `rag/` ↔ `api/`
   seam across this mix is unverified (see Gotchas).
7. **P3 hardening of `mcp/server/server.py` — REPLACED by the sync.** The allowlist file-read
   confinement, destructive-tool gating, debug-off default, request timeouts, and None-safe host
   auth were local mods on the 49-tool server. The current 3-tool upstream server has **no
   destructive tools and no local-file upload paths**, so those controls have nothing to attach
   to. If the 49-tool server is restored from history, the P3 patches must be re-applied on top.

## How it connects

Designed seam: Layer 2 (the orchestrator) calls RAGFlow through MCP and feeds bounded results
to the agent — it does **not** re-wrap RAGFlow REST.
**Reality in this checkout:** the optional LangGraph mode performs server-bound corpus
retrieval and can call only a read-only `ragflow_retrieval` tool for follow-up searches. Since
rescue P10-7 both go through `repo.search_corpus` on the workspace index with the workspace
token (`for_scope`), not through RAGFlow MCP, which stays operator-only (P4-12). The model
supplies only a question; it cannot choose datasets, list datasets or chats, or invoke
mutations. The acceptance `assistant` scenario is the live check, and the full Agent workflow
remains partial. The default `POST /agent` path
still recalls/persists agent memory directly via Postgres. Artifacts produced by agents are
designed to be pushed **back** into RAGFlow datasets (`artifacts/<tenant_id>/<user_id>`),
referenced from `interaction_events.artifact_ref`. See
[`component-status.md`](component-status.md), [`orchestrator.md`](orchestrator.md), and
[`memory-and-persistence.md`](memory-and-persistence.md).

## Gotchas

- `rag/` is present, but the task_executor runtime and live retrieval/parsing remain unverified
  end-to-end in this checkout, and the mixed v0.21.1/v0.27.2 `rag/` tree makes the `rag/` ↔
  `api/` seam a real risk area (see "Local modifications" #6).
- Known blocker (`ragflow/todo.md:230-240`): `Fail to bind embedding model: 'NoneType' object is
  not iterable` breaks parse/retrieval end-to-end. Bind site: `rag/svr/task_executor.py:1484-1496`;
  root cause: no resolvable default embedding model for the tenant.
  - **Fix in flight (unproven):** `scripts/render_ragflow_conf.py` now renders `user_default_llm`
    incl. `default_models` (DashScope) from `secrets.env` into `conf/local.service_conf.yaml`.
    Not yet verified end-to-end — re-run the parse/retrieval repro before relying on it.
- `ragflow/todo.md` still references `ragflow/mcp_test/*` repro records; the sync **deleted
  `mcp_test/`**, so those references dangle, and the tool-matrix results recorded there describe
  the removed 49-tool server.
- PPTX parsing can hard-crash on Linux without ICU; workaround
  `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`.
- **P4 (DEFERRED) — RAGFlow exec-surface lockdown is NOT done.** The exposure-gated hardening of the
  sandbox `/run`, ExeSQL, crawler, and `code_exec` execution surfaces is deferred pending the
  per-surface exposure matrix and a vendored-security exception sign-off (no RAGFlow internal exec
  code is patched in P3). Until P4, treat those surfaces as unhardened. See P4 in
  [`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../plans/2026-06-17-fix-and-improve-roadmap.md).
