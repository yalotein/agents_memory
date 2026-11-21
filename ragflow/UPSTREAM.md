# Upstream

This directory is a vendored copy of [infiniflow/ragflow](https://github.com/infiniflow/ragflow) tag `v0.27.2`, commit `a024bea0cd93f39e6652a42bf84dd20c55bc560b`.

Files kept from this project and not present upstream:

- `environment.yml`
- `how_to_start.md` (its platform links point at `extensions/platform/` since 0.3.0)
- `memory.md`
- `todo.md`
- `LEGACY_NEXT.md`
- `MIGRATION_VUE.md`
- `TIMEOUT_CONFIG_CHANGES.md`
- `RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md`
- `conf/SERVICE_CONF_ENV.md`

## Local modifications to the vendored tree

### 2026-11 agents-memory release modifications

Authoritative per-file ledger of every vendored path changed since the `1fc9fa9` baseline (one
bullet per full repo path; the dated sections below give the detail). Each modified code file
carries a one-line `Modified by agents-memory; see ragflow/UPSTREAM.md` notice, and each file
agents-memory created carries `Added by agents-memory; see ragflow/UPSTREAM.md` (Apache-2.0
section 4(b)); JSON and Markdown files are ledgered only. Re-verify after any sync or vendored
edit: every path printed by `git diff --name-only 1fc9fa9...HEAD -- ragflow/` must appear
here (`tests/test_vendored_ragflow.py` enforces both rules).

Release candidate (`d4170cd`, 2026-11-17, before the rescue task ids):

- `ragflow/web/src/layouts/components/global-navbar.tsx` — Workbench and Guide links (+34) shown
  only when `workbenchUrl` is set; why: link the RAGFlow UI back to the Workbench. Later
  reworked by P0-6 and P5-8.
- `ragflow/web/src/locales/en.ts`, `ragflow/web/src/locales/zh.ts` — strings for those links and
  the Begin-node mode labels; why: no raw keys in the UI. Later reworked by P5-8.
- `ragflow/web/src/pages/agent/form/begin-form/index.tsx` — a short description next to each mode
  name; why: the bare mode names were ambiguous. Later reworked by P5-8.
- `ragflow/docker/docker-compose.yml` — `mem_limit: 6g` on the RAGFlow service; why: a runaway worker
  cannot exhaust host memory. Later edited by P6-3.
- `ragflow/docs/references/http_api_reference.md`, `ragflow/docs/release_notes.md` (docs only) —
  broken relative links repointed to existing pages; why: the links were dead.
- `ragflow/internal/harness/README.md` (docs only) — LICENSE link path fixed; why: the link was
  dead.

Rescue tasks (2026-11-20):

- `ragflow/web/src/layouts/components/header.tsx`,
  `ragflow/web/src/hooks/use-user-setting-request.tsx`,
  `ragflow/web/src/pages/user-setting/sidebar/index.tsx`,
  `ragflow/web/src/pages/home/applications.tsx`,
  `ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx` (added) — member mode hides
  Agents, Memories, Files and the tenant list; why: members must not reach workspace-denied
  families (P0-6). Detail: "2026-11-19 workspace member mode" below.
- `ragflow/mcp/server/server.py` — static tool descriptions, trimmed `ragflow_retrieval` schema,
  plain-text errors; why: no dataset names leak to a client that only lists tools (P4-12).
  Detail: "2026-11-20 RAGFlow MCP trimmed and operator-only" below.
- `ragflow/web/src/layouts/components/workspace-chip.tsx` (added),
  `ragflow/web/src/layouts/components/__tests__/workspace-chip.test.tsx` (added),
  `ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts` (added),
  `ragflow/web/src/hooks/logic-hooks.ts`, `ragflow/web/src/locales/zh-traditional.ts`, and again
  `global-navbar.tsx`, `header.tsx`, `begin-form/index.tsx`, `en.ts`, `zh.ts` — workspace chip,
  help-button guide, locale-following Begin-node labels; why: one switcher replaces six pills
  (P5-8). Detail: "agents-memory member mode: workspace chip (P5-8)" below.
- `ragflow/docker/.env.example` (new, derived from upstream `docker/.env`),
  `ragflow/docker/docker-compose-base.yml`, and again `ragflow/docker/docker-compose.yml` —
  tracked env template with blank passwords; every published port bound to
  `${RAGFLOW_BIND_HOST:-127.0.0.1}`; why: boot from a clone without network-exposed services
  (P6-3). Detail: "2026-11-20 Docker stack bound to loopback" below.
- `ragflow/api/ragflow_server.py` — `run_server()` calls `ensure_private_key()` before
  `init_web_db()`; why: a native start failed on the first login (P6-4). Detail: "2026-11-20
  native start creates the RSA key" below.
- `ragflow/web/src/components/am-annotations/anchor.ts` (added),
  `ragflow/web/src/components/am-annotations/anchor.test.ts` (added) — quote-anchored locator
  math for viewer annotations; why: annotations survive text drift (P9-2). Detail: "2026-11
  agents-memory viewer annotations (P9)" below.
- `ragflow/web/src/components/am-annotations/api.ts`, `selection-popover.tsx`,
  `annotation-panel.tsx`, `am-annotations.css`, `index.ts`, `test-utils.tsx`,
  `annotation-panel.test.tsx` (all added), and again `ragflow/web/src/locales/en.ts`,
  `ragflow/web/src/locales/zh.ts`, `ragflow/web/src/locales/zh-traditional.ts`,
  `ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts` — viewer annotation client,
  panel and static `amAnnotations` keys; why: members annotate inside the document viewer
  (P9-3). Detail: "2026-11 agents-memory viewer annotations (P9)" below.
- `ragflow/web/src/components/am-annotations/use-pdf-annotations.tsx`,
  `use-pdf-annotations.test.tsx` (added) and `ragflow/web/src/components/document-preview/pdf-preview.tsx`
  — PDF previewer hook: annotation highlights, Annotate on a selection, the panel; five gated
  lines, upstream behavior unchanged without `workbenchUrl` (P9-4). Detail: "2026-11
  agents-memory viewer annotations (P9)" below.
- `ragflow/web/src/components/am-annotations/text-annotations.tsx`, `text-annotations.test.tsx`
  (added) and `ragflow/web/src/components/document-preview/txt-preview.tsx`,
  `ragflow/web/src/components/document-preview/md/index.tsx` — text and Markdown previewer
  wrapper: Annotate on a selection, quote re-anchored highlights, the panel; four lines per
  previewer, upstream DOM unchanged without `workbenchUrl` (P9-5). Detail: "2026-11
  agents-memory viewer annotations (P9)" below.
- `ragflow/UPSTREAM.md` — this ledger; the notice lines in all files above and in the five
  2026-10 code files (`ragflow/common/constants.py`, `ragflow/rag/llm/embedding_model.py`,
  `ragflow/rag/llm/ocr_model.py`, `ragflow/rag/llm/rerank_model.py`,
  `ragflow/deepdoc/parser/mineru_parser.py`); why: Apache-2.0 section 4(b) (P6-5).
- `ragflow/agent/tools/retrieval.py`, `ragflow/agent/component/message.py`,
  `ragflow/api/apps/restful_apis/document_api.py`, `ragflow/api/apps/restful_apis/chat_api.py`,
  `ragflow/admin/server/admin_server.py`, and again `ragflow/docker/docker-compose.yml` —
  tenant checks on agent dataset and memory ids, thumbnails, document images, mindmap and
  recommendation; admin server bind host from `ADMIN_SVR_HOST` (default `127.0.0.1`); why: a
  token of one tenant could read another tenant's objects by id, and the admin server listened
  on every interface (P10-1). Detail: "2026-11-20 cross-tenant guards and admin bind host
  (P10-1)" below.
- `ragflow/admin/server/services.py` — `UserMgr.get_user_details` (admin `GET /users/<email>`)
  also returns the user `id`; why: the provisioner client (P10-3) must recover the RAGFlow
  user id of a tenant user that already exists (create answered 409), and no admin route
  returned it.
- `ragflow/web/src/pages/agent/index.tsx`, and again
  `ragflow/web/src/layouts/components/global-navbar.tsx`,
  `ragflow/web/src/layouts/components/__tests__/global-navbar.test.tsx` — member mode shows
  Agents, Memories and Files again; the agent page's "Embed into site" item is hidden in
  member mode; `ragflow/web/src/pages/home/applications.tsx` is restored to upstream; why:
  each workspace has its own RAGFlow tenant, so these families are workspace-owned (owner
  decision 14), while embedding needs the denied `/system/tokens` (P10-13). Detail: "2026-11-20
  member mode reopens Agents, Memories and Files (P10-13)" below.
- `ragflow/how_to_start.md` — platform links point at `extensions/platform/`; why: the platform
  package moved there (P13-3, CODE-10).
- `ragflow/web/src/pages/dataset/setting/python/index.tsx`,
  `ragflow/web/src/hooks/use-warn-empty-model.tsx`,
  `ragflow/web/src/pages/dataset/setting/python/member-mode.test.tsx` (added),
  `ragflow/web/src/hooks/__tests__/use-warn-empty-model.test.tsx` (added) — member mode hides the
  dataset settings data-source control and the no-model reminder no longer redirects to the model
  settings; why: the gateway denies `/connectors` and `/providers`, so both were dead ends (R4).
  Detail: "2026-11-21 member mode dataset settings (R4)" below.

### 2026-10-13 deployment verification corrections

- `web/src/**/lib/` sources were omitted or stale because the parent repository
  ignored every `lib/` directory. Restored/aligned 26 source files to this pinned
  upstream commit (`a024bea0cd93f39e6652a42bf84dd20c55bc560b`), verifying Git blob
  SHA-1 for downloaded files. The parent ignore rule now includes frontend source
  libraries. This restores upstream code rather than inventing replacement editors.
- `web/vite.config.ts`: Less preprocessing uses no worker pool; default minifier
  is esbuild and source maps are opt-in. Production build passed with these
  resource-conscious settings; strict TypeScript checking still has unresolved
  diagnostics and is not claimed green. No CSS/layout hierarchy was changed.
- Frontend QA corrections: restored metadata field discovery to the existing
  flattened metadata endpoint, repaired skill type exports and numeric/word task
  status typing, matched the FunASR endpoint default to the backend, preserved
  switch/label association, and corrected equation escaping without damaging TeX
  matrix separators. Form/schema/file-upload type repairs are in progress.
- Jest supports the actual Markdown ESM dependency chain and executes the real
  raw-HTML/sanitization pipeline. Corrected stale connection/retrieval/scroll
  fixtures instead of disabling assertions. All 69 suites/388 tests passed
  before the latest additional regression and type repairs; reruns are required.
- Full release work is tracked in the parent [execution plan](../docs/plans/2026-10-13-deep-test-execution.md).

### 2026-11 agents-memory viewer annotations (P9)

| File | Task | Date | Change |
| --- | --- | --- | --- |
| `ragflow/web/src/components/am-annotations/anchor.ts` | P9-2 | 2026-11-20 | added; not imported by upstream code yet. Pure functions: PDF selection to normalized rects (one page, at most 50 rects) and back to a unit-size `ScaledPosition`; text anchors re-resolved by quote (nearest occurrence to the stored offset, UTF-16 units); DOM range to offsets and back; preview URL to document id. |
| `ragflow/web/src/components/am-annotations/anchor.test.ts` | P9-2 | 2026-11-20 | added; not imported by upstream code yet. Jest tests for `anchor.ts`. |
| `ragflow/web/src/components/am-annotations/api.ts` | P9-3 | 2026-11-20 | added; not imported by upstream code yet. Same-origin `POST /am/v1/tools/*` client (`X-AM-Workbench: 1`, never `Authorization`), `AmError`, the per-mount `GET /workbench/session` context, and react-query hooks to list (15 s poll, stops on error; 401/403/404 drops cached rows), create and delete annotations. |
| `ragflow/web/src/components/am-annotations/selection-popover.tsx` | P9-3 | 2026-11-20 | added; not imported by upstream code yet. Annotate button for a fresh selection and the comment form shared with the panel; a result without `annotation_id` keeps the draft and shows the warning. |
| `ragflow/web/src/components/am-annotations/annotation-panel.tsx` | P9-3 | 2026-11-20 | added; not imported by upstream code yet. Right-edge panel: `aria-expanded` toggle, text-only rows, New annotation form prefilled from the draft, Radix delete dialog (only when `can_delete === true`), `status` and `alert` live regions. |
| `ragflow/web/src/components/am-annotations/am-annotations.css` | P9-3 | 2026-11-20 | added; panel layout and the `::highlight(am-annotation)` style with a `.dark` variant. |
| `ragflow/web/src/components/am-annotations/index.ts` | P9-3 | 2026-11-20 | added; re-exports `AnnotationPanel`, `SelectionPopover`, `useAmContext`, `amTool`, `AmError`. |
| `ragflow/web/src/components/am-annotations/test-utils.tsx` | P9-3 | 2026-11-20 | added; test-only fetch recorder, rows, wrapper, panel harness, language, selection and PDF-position helpers; never imported by product code. |
| `ragflow/web/src/components/am-annotations/annotation-panel.test.tsx` | P9-3 | 2026-11-20 | added; Jest tests for the panel and client. |
| `ragflow/web/src/locales/en.ts` | P9-3 | 2026-11-20 | static `amAnnotations` keys for the viewer annotation panel; upstream behavior unchanged. |
| `ragflow/web/src/locales/zh.ts` | P9-3 | 2026-11-20 | static `amAnnotations` keys for the viewer annotation panel; upstream behavior unchanged. |
| `ragflow/web/src/locales/zh-traditional.ts` | P9-3 | 2026-11-20 | static `amAnnotations` keys for the viewer annotation panel; upstream behavior unchanged. |
| `ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts` | P9-3 | 2026-11-20 | `KEYS` gains the 29 `amAnnotations.*` keys. |
| `ragflow/web/src/components/am-annotations/use-pdf-annotations.tsx` | P9-4 | 2026-11-20 | added; `useAmPdfAnnotations(url, base)`: appends `am:`-prefixed highlights for rows with rects after the base highlights (body as the popup comment), returns the Annotate popover for a one-page text selection (guidance for multi-page or over-long selections, `null` for area/image selections), keeps the draft in hook state so a click-away leaves it for the panel form, and renders the panel (Show in document scrolls to the page). Disabled without `workbenchUrl`: returns `base` itself, a no-op selection handler and no panel. |
| `ragflow/web/src/components/am-annotations/use-pdf-annotations.test.tsx` | P9-4 | 2026-11-20 | added; Jest tests for the PDF hook. |
| `ragflow/web/src/components/document-preview/pdf-preview.tsx` | P9-4 | 2026-11-20 | five gated lines: the hook import, `const am = useAmPdfAnnotations(url, state)`, `onSelectionFinished={am.onSelectionFinished}`, `highlights={am.highlights}`, `{am.panel}` after `</Loader>` (so the panel lists notes even when the PDF fails to load); upstream behavior unchanged without `workbenchUrl`. |
| `ragflow/web/src/components/am-annotations/text-annotations.tsx` | P9-5 | 2026-11-20 | added; `<AmTextAnnotations url>` wraps a text previewer's content: records the last non-collapsed selection inside the text (`selectionchange`, `mouseup`, `keyup`) and offers Annotate with the quote and UTF-16 offsets (guidance instead for quotes over 8,000 units); once the text is present, re-anchors rows by quote nearest the stored offset, draws them as one global CSS highlight `am-annotation` when `CSS.highlights` exists, and passes unresolved ids to the panel (Show in document scrolls to the range). Disabled without `workbenchUrl`: renders the children unwrapped. |
| `ragflow/web/src/components/am-annotations/text-annotations.test.tsx` | P9-5 | 2026-11-20 | added; Jest tests for the text and Markdown wrapper. |
| `ragflow/web/src/components/document-preview/txt-preview.tsx` | P9-5 | 2026-11-20 | four lines: notice, import, and `<AmTextAnnotations url={url}>` around the `{!loading && <pre>}` line, outside the conditional so the panel lists notes even when the file fails to load; upstream behavior unchanged without `workbenchUrl`. |
| `ragflow/web/src/components/document-preview/md/index.tsx` | P9-5 | 2026-11-20 | four lines: notice, import, and `<AmTextAnnotations url={url}>` around the `<article>` inside `{!loading && (...)}`; the error early return keeps the panel hidden when the file fails (documented limit); upstream behavior unchanged without `workbenchUrl`. |
| `ragflow/web/src/components/am-annotations/use-pdf-annotations.tsx` | P9 exit | 2026-11-21 | returns `onReady`; while enabled, passes one empty highlights array until the highlighter has called `scrollRef` (its viewer exists), then the merged list. A new array during viewer init made `PdfHighlighter` throw `reading 'getPageView'` and the chunk page show "File error" (the same throw happens upstream when the chunk highlights arrive in that window). |
| `ragflow/web/src/components/am-annotations/use-pdf-annotations.test.tsx` | P9 exit | 2026-11-21 | the merge test checks the stable empty array before `onReady` and the merged list after it. |
| `ragflow/web/src/components/document-preview/pdf-preview.tsx` | P9 exit | 2026-11-21 | one more line: `am.onReady()` inside the existing `scrollRef` callback (9 changed lines in this file). |
| `ragflow/web/src/components/am-annotations/am-annotations.css` | P9 exit | 2026-11-21 | `.pdfViewer .textLayer > .PdfHighlighter__highlight-layer { z-index: 2 }`: pdf.js gives every direct `.textLayer` child `z-index: 1`, so the highlight layer was above the text only when appended after the spans; hover on a highlight must reach it. |

### 2026-11-20 cross-tenant guards and admin bind host (P10-1)

Upstream checks ownership on most routes, but these paths accept any id. Each guard reuses an
upstream check (`KnowledgebaseService.accessible`, `DocumentService.accessible`,
`SearchService.query(tenant_id=..., id=...)`) and answers with the error the handler already
returns.

- `agent/tools/retrieval.py` — `_retrieve_kb` keeps only datasets that pass
  `KnowledgebaseService.accessible(kb.id, canvas tenant)`; an all-foreign list raises the
  existing "No dataset is selected.". `_retrieve_memory` keeps only memories of the canvas tenant.
- `agent/component/message.py` — memory saves go only to the canvas tenant's memories; none left
  skips the save.
- `api/apps/restful_apis/document_api.py` — `/thumbnails` drops `doc_ids` the caller cannot
  access; `/documents/images/<bucket>-<key>` answers "Image not found." unless the bucket is a
  dataset the caller can access (so Files-folder and sandbox buckets are refused).
- `api/apps/restful_apis/chat_api.py` — `/chat/mindmap` and `/chat/recommendation` refuse a
  `search_id` of another tenant, mindmap refuses inaccessible `kb_ids` and runs as the caller's
  tenant (`RetCode.ARGUMENT_ERROR`, "No authorization.").
- `admin/server/admin_server.py` — binds `ADMIN_SVR_HOST` (default `127.0.0.1`, was `0.0.0.0`).
- `docker/docker-compose.yml` — `ADMIN_SVR_HOST=0.0.0.0` in the `ragflow-cpu` and `ragflow-gpu`
  environment, because a loopback bind inside the container is unreachable through the published
  port; that port is bound to `${RAGFLOW_BIND_HOST:-127.0.0.1}` (P6-3).
- Tests: `tests/test_vendored_ragflow.py`, `tests/extensions/test_ragflow_cross_tenant_live.py`.

### 2026-11-21 member mode dataset settings (R4)

Both edits are gated by `appConf.workbenchUrl`; upstream behavior is unchanged without it.

- `web/src/pages/dataset/setting/python/index.tsx` — the data-source section (`Divider` and
  `LinkDataSource`, whose modal lists `GET /connectors` on mount) renders only once `conf.json`
  has loaded and member mode is off; gating on `workbenchUrl` alone still sent one
  `GET /connectors` before `conf.json` arrived.
  The Go-backend variant (`setting/go/`) is not served by agents-memory and is unchanged.
  Test: `web/src/pages/dataset/setting/python/member-mode.test.tsx`.
- `web/src/hooks/use-warn-empty-model.tsx` — in member mode the "add an embedding model and
  LLM" reminder's OK only closes it; it no longer opens `/user-setting/model`, whose
  `/providers` calls the gateway denies. Test: `web/src/hooks/__tests__/use-warn-empty-model.test.tsx`.

### 2026-11-20 member mode reopens Agents, Memories and Files (P10-13)

The gateway forwards member requests with the workspace tenant's own token (P10-8), so the
Agents, Memories and Files families no longer run under a shared identity.

- `web/src/layouts/components/global-navbar.tsx` — P0-6's `visibleMenuItems` filter is
  deleted; all three renderers show every upstream item. The workspace chip stays.
  Test: `web/src/layouts/components/__tests__/global-navbar.test.tsx` (member mode now
  expects `nav-agent`, `nav-memory` and `nav-files`).
- `web/src/pages/home/applications.tsx` — P0-6's removal of the Agents and Memories tabs is
  reverted; the file is byte-identical to upstream again.
- `web/src/pages/agent/index.tsx` — the "Embed into site" menu item renders only when
  `appConf.workbenchUrl` is unset, so the embed dialog (which mints a `/system/tokens` API
  token the gateway denies) stays unreachable in member mode.

### 2026-11-20 native start creates the RSA key (P6-4)

- `api/ragflow_server.py` — `run_server()` calls `api.utils.crypt.ensure_private_key()` before
  `init_web_db()`, the same call `docker/entrypoint.sh` makes, so a native (non-Docker) start
  creates `conf/private.pem` (mode 600) instead of failing on the first login.
  Test: `tests/test_vendored_ragflow.py`.

### 2026-11-20 Docker stack bound to loopback, tracked env template (P6-3)

- `ragflow/docker/.env.example` (new) — upstream `v0.27.2` `docker/.env`
  (sha256 `888ae305ce4da5ad4fb7cd78c8401298605b499e9cce722e733d556d8cda2fdb`) with every
  `*_PASSWORD` value blanked, `OB_SYS_PASSWORD`/`OB_TENANT_PASSWORD` reduced to
  `${OCEANBASE_PASSWORD}` (no default), and `RAGFLOW_BIND_HOST=127.0.0.1` appended. Reason:
  `.env` is git-ignored, so the stack could not boot from a clone, and upstream ships known
  default passwords. `scripts/platform_deploy.py ragflow-env` renders `.env` from it.
- `ragflow/docker/docker-compose.yml` — every published port of `ragflow-cpu` and `ragflow-gpu`
  is prefixed with `${RAGFLOW_BIND_HOST:-127.0.0.1}:`. Reason: upstream binds 0.0.0.0.
- `ragflow/docker/docker-compose-base.yml` — the same prefix on every published port (the
  sandbox executor was already `127.0.0.1:`). Reason: MySQL, MinIO, Elasticsearch and Redis
  were reachable from the network.
- Test: `tests/test_vendored_ragflow.py`, `tests/test_platform_deploy.py`.

### 2026-11-20 RAGFlow MCP trimmed and operator-only

- `mcp/server/server.py` — three changes, so the server leaks no tenant data to a client that
  only lists tools and returns readable errors:
  1. `list_tools` returns static descriptions; it no longer fetches and appends the dataset and
     chat lists (the names leaked to any client holding the key).
  2. `ragflow_retrieval` schema trimmed to `question`, `dataset_ids`, `document_ids`, `top_k`
     (result count, default 5, sent as the connector's `page_size`; the candidate pool stays at
     1024) and `similarity_threshold`. Other arguments are ignored and use connector defaults.
  3. Every `raise Exception([types.TextContent(...)])` raises `Exception(<message text>)`, which
     the mcp low-level server returns as `isError: true` with that text instead of a list repr.
  Reason: RAGFlow MCP is operator-only (it authenticates with the service key and checks no
  agents-memory membership). Test: `tests/test_ragflow_mcp_schema.py`.

### agents-memory member mode: workspace chip (P5-8)

Every edit is gated by `appConf.workbenchUrl` (member mode); upstream behavior is unchanged
without `workbenchUrl`, except the Begin-node labels, which now follow a language switch.

- `web/src/layouts/components/workspace-chip.tsx` (new) — `WorkspaceChip`
  (`data-testid="nav-workspace-chip"`): shows "Team · <name>" or "Personal workspace" from
  `conf.json`; its `DropdownMenu` lists `GET /am/v1/workspaces` (sent with
  `X-AM-Workbench: 1`), switches with `PUT /workbench/session` and then opens
  `/dataset/files/<dataset_id>`, and links to the Workbench Annotations, Memory and
  Workspaces screens. Test: `web/src/layouts/components/__tests__/workspace-chip.test.tsx`.
- `web/src/layouts/components/global-navbar.tsx` — the six Workbench and Workspace guide
  `<li>` pills are removed; each of the three renderers shows the chip right after Home.
  Test: `web/src/layouts/components/__tests__/global-navbar.test.tsx` (`nav-workspace-chip`).
- `web/src/layouts/components/header.tsx` — the `?` button opens `<workbenchUrl>/guide.html`.
- `web/src/hooks/logic-hooks.ts` — `AppConf` gains `workspaceName` and `workspaceKind`.
- `web/src/pages/agent/form/begin-form/index.tsx` — the mode options are built inside
  `BeginForm` with the hook `t` (the module-level `i18next` `t` froze the labels at import
  time, before the locale loaded, and showed raw `flow.` keys).
- `web/src/locales/en.ts`, `zh.ts`, `zh-traditional.ts` — added `header.workspaceTeam`,
  `workspacePersonal`, `workspaceSwitch`, `workspaceAnnotations`, `workspaceMemory`,
  `workspaceManage`; moved `conversationalModeShort`, `taskModeShort`, `webhookModeShort`
  from `knowledgeDetails` to `flow` (and added them to `zh-traditional.ts`); removed
  `header.workbench` and `header.workspaceGuide`. Test:
  `web/src/locales/__tests__/agents-memory-keys.test.ts`.

### 2026-11-19 workspace member mode

Member mode means `appConf.workbenchUrl` is set; the gateway's `conf.json`
always sets it, native `:9380` never does. Every edit below is gated by
`appConf.workbenchUrl`; upstream behaviour is unchanged without it.

- `web/src/layouts/components/global-navbar.tsx` — the three navbar renderers
  hide Agents, Memories and Files (shown again since P10-13); adds test ids
  `nav-memory` and `nav-files`.
  Test: `web/src/layouts/components/__tests__/global-navbar.test.tsx`.
- `web/src/pages/user-setting/sidebar/index.tsx` — the settings sidebar lists
  Profile only.
- `web/src/layouts/components/header.tsx` — skips the tenant list request and
  points the avatar link at Profile.
- `web/src/hooks/use-user-setting-request.tsx` — `useListTenant(enabled = true)`;
  no `GET /tenants` (and no 403 toast) when disabled.
- `web/src/pages/home/applications.tsx` — drops the Agents and Memories tabs
  (reverted in P10-13).

Earlier release edits ledgered here for the first time:

- `web/src/layouts/components/global-navbar.tsx` — Workbench and Guide links
  (shown only when `workbenchUrl` is set; replaced by the workspace chip in P5-8).
- `web/src/locales/en.ts`, `web/src/locales/zh.ts` — strings for those links and
  for the begin-form mode labels.
- `web/src/pages/agent/form/begin-form/index.tsx` — mode options show a short
  description next to each mode name.
- `docker/docker-compose.yml` — `mem_limit: 6g` on the RAGFlow service.
- `docs/references/http_api_reference.md`, `docs/release_notes.md` — broken
  relative links repointed to existing pages.
- `internal/harness/README.md` — LICENSE link path fixed.

The tree is **no longer byte-identical to upstream**. The embedding-bind section
below (2026-09-27) records a fix that did not touch vendored code; the local
modifications landed after that. Per-file ledger, verified 2026-10-03 with
`git diff --stat -- ragflow/` (plus `git status --porcelain -- ragflow/` for the
untracked file). Rerun those commands after any sync to re-verify.

- `common/constants.py` — adds `MINERU_API_TOKEN`, `MINERU_API_BASE` (default
  `https://mineru.net`), and `MINERU_MODEL_VERSION` (default `vlm`) to
  `MINERU_ENV_KEYS` / `MINERU_DEFAULT_CONFIG`: env plumbing for the hosted MinerU path.
- `conf/models/aliyun.json` — adds three Tongyi-Qianwen catalog entries:
  `qwen3.7-text-embedding` (128k context, batch 20), `qwen3.8-flash`
  (vision+chat, tool support), and `qwen3.7-text-rerank` (128k). Model metadata
  only; no credentials.
- `deepdoc/parser/mineru_parser.py` — `MinerUParser` accepts
  `mineru_token` / `mineru_api_base` / `mineru_model_version` (env-aware); when a
  token is set, the availability check passes without `MINERU_APISERVER` and
  `_run_mineru` dispatches to the new hosted-API path `_run_mineru_online`;
  result discovery falls back to mineru.net's `*_content_list.json` naming.
- `rag/llm/embedding_model.py` — DashScope workspace wiring:
  `_dashscope_native_http_api_url` maps `https://{WorkspaceId}.{region}.maas.aliyuncs.com`
  hosts to the SDK-native `/api/v1` path; `QWenEmbed` batch size and truncate limit
  are env-tunable (`DASHSCOPE_EMBED_BATCH_SIZE`, default 10; `DASHSCOPE_EMBED_MAX_TOKENS`,
  default 8192), replacing hardcoded 4/2048 in `encode` and `encode_queries`.
- `rag/llm/ocr_model.py` — `MinerUOcrModel` resolves the new
  `mineru_api_token` / `mineru_api_base` / `mineru_model_version` settings and
  forwards them to `MinerUParser.__init__`; the existing log redaction covers
  the new keys.
- `rag/llm/rerank_model.py` — `QWenRerank` accepts `base_url`, resolves it via
  `_dashscope_native_http_api_url` (same workspace-host mapping), and wraps
  `dashscope.TextReRank.call` in `_dashscope_native_api_url_scope` so the host
  applies per call and is then restored.
- `todo.md` — project-local working notes (not vendored code): the two embedding
  blockers marked resolved 2026-09-27 with root cause and green-run evidence.
- `UPSTREAM.md` (this file) — grew the two sections below after the last commit;
  this rewrite replaces the stale "None / byte-identical" claim with this ledger.

New file, untracked (`git status --porcelain` shows `??`, so it is absent from
the diff stat):

- `deepdoc/parser/mineru_online.py` — official mineru.net client speaking the
  Precision Extract batch API (request upload URL, PUT the file, poll, download
  the result zip), with `model_version_for_backend` mapping, bearer-token auth,
  and zip-slip-safe extraction.

Security check (2026-10-03): none of the diffs contain API keys or tokens — all
credential handling is env-var plumbing (`MINERU_API_TOKEN`, DashScope keys) and
the model catalog is metadata only.

## Embedding-bind failure — root cause and working config (2026-09-27)

**Symptom.** Every parse died at the embedding-bind step
(`rag/svr/task_executor.py` → `task_executor_refactor/task_handler.py::_bind_embedding_model`)
with `Fail to bind embedding model: ...`. The 2026-01 record showed
`'NoneType' object is not iterable`; the current tree raises
`No default embedding model is set.` (`api/db/joint_services/tenant_model_service.py:196`)
— same site, message evolved with the version.

**Root cause (verified against the live deployment on 127.0.0.1:9380).** The tenant
model registry was empty. In this v0.27.2-generation tree:

- `user_default_llm.default_models` in `conf/local.service_conf.yaml` is **not**
  read into any tenant's defaults. `common/settings.py::init_settings` only turns it
  into `settings.EMBEDDING_CFG`, which feeds the **Builtin TEI** embedding path
  (`get_model_config_from_provider_instance`), and `api/db/init_data.py::init_superuser`
  — which runs **only** when the server is started with `--init-superuser` and was
  never run here. Upstream documents the same: "Assigning default models to newly
  registered users through `user_default_llm` is deprecated" (`docs/administrator/configurations/configurations.md`).
- `POST /api/v1/users` (registration) seeds the tenant with **empty** model ids
  (`user_register` sets `"embd_id": ""`), and `resolve_model_config` /
  `get_tenant_default_model_by_type` resolve exclusively from the
  `tenant_model_provider` / `tenant_model_instance` / `tenant_model` tables plus the
  tenant row's `embd_id`.

So `scripts/render_ragflow_conf.py` (rendering DashScope models into
`user_default_llm.default_models`) could never fix this path — the render is
consumed by a code path the parse never takes. The `rag/` ↔ `api/` version-skew
hypothesis was also ruled out: both sides are v0.27.2 and resolution fails in DB
lookups, not imports.

**Working config (pinned, live-verified 2026-09-27).**

- RAGFlow: vendored v0.27.2, `api/ragflow_server.py` + `rag/svr/task_executor.py -i 0`,
  conda env `ragflow`, live on `127.0.0.1:9380`. **Not restarted for this fix.**
- Tenant bootstrap (RAGFlow's own REST, key redacted):
  1. `POST /api/v1/users` (register; seeds an empty-default tenant).
  2. `POST /api/v1/auth/login` (password payload = base64(RSA(crypt)) via `api/utils/crypt.py`) → JWT in the `Authorization` response header.
  3. `POST /api/v1/system/tokens` → `RAGFLOW_API_KEY`.
  4. `PUT /api/v1/providers` `{provider_name: Tongyi-Qianwen}`.
  5. `POST /api/v1/providers/Tongyi-Qianwen/instances` `{instance_name: dashscope, api_key, base_url, model_info: [{model_name, model_type: [embedding]}]}` — RAGFlow live-verifies the key+model (`tenant_model.extra.verify = "success"`).
  6. `PATCH /api/v1/models/default` `{model_provider: Tongyi-Qianwen, model_instance: dashscope, model_name, model_type: embedding}`.
- Embedding model: `qwen3.7-text-embedding` (DashScope-compatible dedicated endpoint),
  registered as `qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`.
- Green run: fixture upload → parse (task done ~4.8s, `embd_id` bound) → 1 chunk →
  retrieval similarity 0.417; `tests/extensions/test_ragflow_index_live.py` 3/3
  unskipped; platform `search_corpus` returns `source: "ragflow_corpus"` results.

Full evidence: `docs/issues/2026-09-27-embedding-blocker-verification.md` (resolved)
and `docs/changelogs/2026-09-27-embedding-blocker-fix.md`.
