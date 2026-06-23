# Layer 3 — RAGFlow Capability Layer

> **Status:** 🔌 vendored & ✅ present (MCP server + local tools). P3 runtime hardening applied to
> `mcp/server/server.py` (allowlist file-read confinement on both read sites, uniform
> destructive-tool gating, env-driven debug off by default, request timeouts, None-safe host-mode
> auth). **P4 RAGFlow exec-surface lockdown (sandbox `/run`, ExeSQL, crawler, `code_exec`) remains
> DEFERRED.** The real upstream v0.21.1 `rag/` tree is now vendored; the Vue frontend it references
> remains 📐 absent — see [`component-status.md`](component-status.md).

`ragflow/` is a vendored copy of upstream [RAGFlow](https://github.com/infiniflow/ragflow) (~78 MB).
In the three-layer model it is **Layer 3: the capability / Artifact side**. It owns knowledge bases,
document parsing/chunking/embedding, retrieval/reranking, and chat assistants. The rest of the
system reaches these capabilities **exclusively through the MCP server** — not by importing RAGFlow
internals.

Per "Memory ≠ Artifact" ([`overview.md`](overview.md)), RAGFlow handles **business documents and
retrieval**, never agent reasoning state.

## What RAGFlow provides

- **Knowledge bases (datasets):** create/list/update/delete; upload, parse, chunk, index documents.
- **Document parsing:** `deepdoc/parser/` (pdf, docx, excel, html, markdown, json, plus mineru /
  docling / figure parsers) and `deepdoc/vision/` (OCR/layout).
- **Retrieval:** chunk-level semantic retrieval + retrieval-test.
- **Conversations / chat assistants:** dialog + session CRUD, `ragflow_sessions_ask` (SSE).
- **RAGFlow's own agent/canvas engine** (`ragflow/agent/`): a separate workflow engine with its own
  components, tools, and prebuilt templates. **This is not our orchestrator** — our LangGraph
  orchestrator (Layer 2) is a different thing that *calls* RAGFlow via MCP.

## Service topology

| Process | Entry | Port | Notes |
|---------|-------|------|-------|
| Backend API | `api/ragflow_server.py` (Flask) | **9380** | routes under `/v1/*`; port from `conf/service_conf.yaml` |
| Admin | — | 9381 | `admin:` block in service_conf |
| Task executor | `rag/svr/task_executor.py 0 &` | — | async parse/embed/index worker · present via vendored `rag/`; full worker runtime still unverified |
| **MCP server** | `mcp/server/server.py` | **9382** | streamable-http at `/mcp/` |
| Frontend (dev) | `web/` (React/UmiJS) | 3001 | docs describe a Vue/Vite app that isn't here |
| Infra (compose) | `docker/docker-compose-base.yml` | — | MySQL `rag_flow`, Redis, Elasticsearch/Infinity, MinIO |

The infra (MySQL/Redis/ES/MinIO) is RAGFlow's own datastore — **distinct** from the
[self-hosted Supabase](supabase-stack.md) that backs *agent memory*.

## The MCP server — the integration seam

`ragflow/mcp/server/server.py` (~3,400 lines) is the single door through which Layer 1 and Layer 2
use RAGFlow. It registers **49 tools** in two families:

- **25 `ragflow_*`** — upstream-style, wrapping the RAGFlow Python SDK: dataset / document / chunk
  CRUD, parse / stop-parse, upload / download, chat-assistant + session lifecycle,
  `ragflow_retrieval`, `ragflow_sessions_ask`.
- **24 `ragflow_web_*`** (**local addition**) — bypass the SDK and call the `/v1` web API directly,
  so they operate on the same data the web UI sees: `web_create_kb`/`list_kbs`/…, document and chunk
  ops, `web_retrieval_test`, dialog management, and a **PDF annotation subsystem**
  (`web_create_annotation`, `web_create_highlight_annotation`, `web_create_comment_annotation`,
  list/update/delete). The transport also supports a `paths` argument for trusted local-file uploads
  in self-host mode — **P3 confines this to an allowlist root** (see below).

Two run modes:
- **`self-host`** — single tenant, a fixed `--api-key` (e.g. `ragflow-mcp-test-token`).
- **`host`** — multi-tenant; an `Authorization` header is passed per call. **P3 makes the host-mode
  header lookup None-safe** — a missing/`None` `experimental` capabilities object yields a clean
  `401`-style "API key required" error instead of an `AttributeError`.

Start it:
```bash
python -u mcp/server/server.py \
  --base-url http://127.0.0.1:9380 --host 127.0.0.1 --port 9382 \
  --mode self-host --api-key ragflow-mcp-test-token
```

## Local modifications vs. upstream

1. **`ragflow_web_*` MCP tools incl. PDF annotations** — let the MCP layer drive live web-API state
   and create highlight/comment annotations (an Artifact-layer feature).
2. **Optional backend hosting of the frontend** — `api/frontend.py` serves a built SPA when
   `RAGFLOW_SERVE_FRONTEND=1` (default dist `knowledge/frontend-vue/dist`, **absent here**), with
   history fallback for non-`/v1`,`/apidocs`,`/flasgger_static` paths.
3. **Extended LLM timeout** — `TIMEOUT_CONFIG_CHANGES.md` + `configure_timeout.sh` raise default
   `LM_TIMEOUT_SECONDS` 600 → 1800 in `rag/llm/chat_model.py` (env-overridable) to survive slow
   remote LLM/embedding APIs. The target path now exists through the upstream `rag/` vendor copy;
   verify the timeout patch before relying on it because this table-init vendor pass did not
   overwrite existing RAGFlow files.
4. **Vue migration (documented, not applied)** — `MIGRATION_VUE.md` / `LEGACY_NEXT.md` describe a
   Next/React → Vue 3 move. The tree still ships React `web/` and has no `knowledge/`.
5. **Stable dev `secret_key`** in `service_conf.yaml` so dev tokens survive restarts.
6. **Upstream `rag/` vendor addition for the Postgres table-init seam** — copied upstream RAGFlow
   v0.21.1 `rag/` into `ragflow/rag/` additively with no overwrites, and removed the stale
   `ragflow/rag/` ignore rule so the real package is tracked. No top-level upstream `common/`
   directory exists in v0.21.1, so no `ragflow/common/` files were added by this pass.
7. **P3 runtime hardening of `mcp/server/server.py`** (documented local-mod — the only vendored file
   touched here):
   - **Opt-in allowlist file-read confinement** at **both** local-path read sites
     (`web_upload_documents_json`'s `p.open('rb')` and the SDK `upload`'s `read_bytes()`): local
     `paths` are resolved and must sit under an env-configured allowlist root, and host mode disables
     them entirely. A path outside the root (e.g. `/etc/passwd`) is rejected before any open.
   - **Uniform destructive-tool gating** — every delete/rm tool, including the `web_*` and chunk
     variants, requires **both** `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true` **and** the matching
     `confirm` token (`DELETE_DATASETS` / `DELETE_DOCUMENTS` / `DELETE_CHATS` / `DELETE_SESSIONS` /
     `DELETE_CHUNKS`), so no destructive tool is reachable on flag-or-confirm alone.
   - **Env-driven Starlette `debug`** (default **off**) instead of a hardcoded `debug=True`, so
     tracebacks aren't leaked by default.
   - **Request timeouts** on the outbound `requests.*` calls to the RAGFlow backend, so a hung
     backend can't pin an MCP worker indefinitely.
   - **None-safe host-mode auth** (see "Two run modes" above).

## How it connects

Layer 2 (the orchestrator) loads RAGFlow tools via `load_mcp_tools(session)` against
`RAGFLOW_MCP_URL=http://127.0.0.1:9382` and feeds them to `create_agent(...)` — it does **not**
re-wrap RAGFlow REST. Artifacts produced by agents are pushed **back** into RAGFlow datasets
(`artifacts/<tenant_id>/<user_id>`), referenced from `interaction_events.artifact_ref`. See
[`orchestrator.md`](orchestrator.md) and [`memory-and-persistence.md`](memory-and-persistence.md).

## Gotchas

- `rag/` is now present, but full `task_executor` startup and live retrieval/parsing remain
  unverified in this checkout; the 2026-06-23 run only proved the lightweight relational
  `init_database_tables()` path.
- Destructive MCP tools (every `*delete*`/`*rm*`, incl. `web_*` and chunk variants) are uniformly
  gated (P3): each requires `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true` **and** the matching `confirm`
  token — neither the flag nor the token alone is enough.
- `mcp/server/server.py`'s local-`paths` upload is now allowlist-confined (P3) and disabled in host
  mode, so it can only read files under the configured root.
- Known blocker (`todo.md`): `Fail to bind embedding model: 'NoneType' object is not iterable`
  breaks parse/retrieval end-to-end. Fix before relying on real RAG.
- PPTX parsing can hard-crash on Linux without ICU; workaround
  `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`.
- **P4 (DEFERRED) — RAGFlow exec-surface lockdown is NOT done.** The exposure-gated hardening of the
  sandbox `/run`, ExeSQL, crawler, and `code_exec` execution surfaces is deferred pending the
  per-surface exposure matrix and a vendored-security exception sign-off (no RAGFlow internal exec
  code is patched in P3). Until P4, treat those surfaces as unhardened. See P4 in
  [`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../plans/2026-06-17-fix-and-improve-roadmap.md).
