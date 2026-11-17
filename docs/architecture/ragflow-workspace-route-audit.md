# RAGFlow routes inside an agents-memory workspace

**Reviewed:** 2026-11-17. This is a source-level review of RAGFlow v0.27.2 routes in
`ragflow/web/src/routes.tsx`, the gateway policy in `web_gateway.py`, and local gateway
requests. The 2026-11-17 bilingual walkthrough demonstrates the workspace entry, shared-document
upload/parse, retrieval, cited chat, Search, and Agent retrieval.

## Gateway rules

### Product direction correction — 2026-11-17

Agents-memory is the sign-in and workspace-selection layer; entering a workspace should retain
RAGFlow's native functionality. The earlier rule that every API without an explicit workspace
mapping must be denied was too broad and is superseded. Every RAGFlow API now requires an active,
agents-memory-verified workspace session, then passes through by default. The gateway keeps the
product-confirmed boundaries: dataset operations are limited to the selected workspace, and Chat
and saved Search records remain account-private. Chat attachment uploads use RAGFlow's native
`/documents/upload` API and pass through. The deployment uses one RAGFlow service identity, so
other native RAGFlow resources and settings remain service-tenant-wide, as they are in RAGFlow.

The gateway requires an active agents-memory workspace session for every `/api/*` and `/v1/*`
request. It replaces client credentials with the server-held RAGFlow credential. Native operations
pass through by default; dataset/document IDs, Chat IDs, and Search IDs are checked against their
confirmed workspace/account bindings. Denials use a RAGFlow-style `message` response. All other
RAGFlow objects use the shared service identity and are visible at that service-tenant scope.

Membership directories are cached for at most three seconds per key to coalesce parallel native-UI
requests. Explicit workspace entry and Workbench refresh bypass the cache; successful team/invite
mutations invalidate the current key's entry. A removal by another owner may take up to three
seconds to reach an already-open gateway session.

## Page-by-page review

| RAGFlow route/page family | Data and operations | Workspace behavior | Implemented behavior / walkthrough |
|---|---|---|---|
| `/` Home | Tenant dashboard and global summaries | Page redirects to Workspace chooser until a workspace session exists. With an active workspace, native APIs pass through. | Workspace entry establishes the session used by native RAGFlow pages. |
| `/datasets` | Dataset directory, owner filters, create/delete/manage datasets | Dataset list is rewritten to the selected dataset; operations on foreign dataset IDs are denied. Creating unrelated datasets and deleting the bound workspace dataset remain controlled by workspace lifecycle. | The gateway presents the selected workspace dataset and constrains dataset operations to it. |
| `/dataset/files/:id` | Dataset metadata, document upload/parse/list/delete, chunks, preview, images | Bound dataset and its chunks are allowed; global document/image IDs are checked against the selected dataset; global ingest requires every document ID to belong to it. | The walkthrough demonstrates shared-document upload and parse; the gateway scopes file operations to the selected dataset. |
| `/dataset/retrieval/:id` | Retrieval test against a dataset | Only the selected dataset ID is allowed; foreign IDs fail closed. | The gateway scopes retrieval requests to the selected dataset. |
| `/dataset/knowledge-graph/:id` | Dataset knowledge graph | Dataset ID must match selected workspace. | The gateway applies the selected dataset context to these operations. |
| `/logs/:id` | Dataset operation logs | Dataset-scoped requests are allowed only for the selected dataset. | The gateway applies the selected dataset context to these operations. |
| `/dataset/configuration/:id` | Parser and dataset settings | Dataset requests are checked against the selected workspace; native provider/model settings pass through with the configured RAGFlow service identity. | The gateway applies the selected dataset context to these operations. |
| `/dataset/compilation/:id`, `/compilation-templates*` | Dataset compilation and reusable template management | Dataset-bound requests use the selected dataset context; other native operations pass through with the configured RAGFlow service identity. | The gateway applies the selected dataset context to these operations. |
| `/chats`, `/chat/:id` | Chat list, creation, settings, sessions, completions, attachments | List is filtered by agents-memory account marker. Chat detail and completion require ownership and permitted dataset IDs. The native `/documents/upload` attachment parser is allowed through. | The walkthrough demonstrates chat against shared workspace documents. Native chat requests and attachment uploads pass through the authorized gateway; chat records are account-private. |
| `/searches`, `/search/:id` | Saved search creation, list, update/delete, retrieval completion | Search list and details are filtered by account marker. Search dataset IDs must be the selected dataset; pinned document IDs are verified against that dataset. | The walkthrough demonstrates representative Search creation and completion; saved Search records remain account-private. |
| `/search/share`, `/search/share/*` | Public/shared Search links | Native share APIs pass through after workspace entry; private saved Search records remain account- and dataset-checked on `/searches/*`. | Native share routes pass through after workspace entry. |
| `/agents`, `/agent-list`, `/agent-templates`, `/agent/:id`, `/agent/:id/explore`, `/agent-log-page/:id`, `/dataflow-result` | Workflow/Agent definitions, attachments, logs, execution results | Native APIs pass through at the shared RAGFlow service-tenant scope after workspace entry. | Native RAGFlow operations pass through the authenticated workspace gateway using the configured service identity. |
| `/memories`, `/memory/*` | RAGFlow's internal Agent memory | Native APIs pass through at the shared RAGFlow service-tenant scope. This remains distinct from agents-memory durable memory. | Native RAGFlow operations pass through the authenticated workspace gateway using the configured service identity. |
| `/files`, `/files/skills` | RAGFlow global file manager and skill files | Native APIs pass through at the shared RAGFlow service-tenant scope. | Native RAGFlow operations pass through the authenticated workspace gateway using the configured service identity. |
| `/user-setting/profile`, `/user-setting/model`, `/user-setting/team`, `/user-setting/api`, `/user-setting/mcp`, `/user-setting/data-source`, `/user-setting/chat-channel` | Profile, model providers, API/MCP credentials, integrations, and tenant membership | Native APIs pass through to the shared RAGFlow service identity after workspace entry. | Provider model discovery is available through the authenticated workspace gateway; native settings use the configured service identity. |
| `/chunk*`, `/parsed*`, `/result*`, `/document/:id` | Chunk detail, parse result, document viewer | Chunk routes must carry the selected dataset ID. Global document detail/preview is allowed only when the document belongs to that dataset. | Document and chunk requests carry the selected dataset context. |
| `/skills`, `/chat-channel`, `/user-setting/*` | Skill library and channel integrations | Native APIs pass through to RAGFlow; RAGFlow's own service-user permissions still apply. | Native requests pass through the authenticated workspace gateway using the configured RAGFlow service identity. |
| `/admin*` | RAGFlow system administration | Requests pass through with the service credential; RAGFlow decides whether the service identity has admin rights. | Native requests pass through the authenticated workspace gateway using the configured RAGFlow service identity. |
| `/login*`, `/logout`, chat/agent widgets and share pages | Authentication or public/embed flows | Login routes return to agents-memory. RAGFlow API requests without a selected workspace return 401; after entry, native share/embed operations pass through. | Login returns users to agents-memory; native pages use the workspace session. |

## Why users saw frequent 403s

The gateway previously rejected native RAGFlow APIs that were not in its allowlist. That blocked
chat attachment upload and many visible native pages. This was an over-broad policy. The gateway now
requires agents-memory authorization at entry and passes native RAGFlow APIs through by default;
explicit workspace dataset and personal Chat/Search ownership checks remain.

## Demonstrated workflow

The bilingual walkthrough demonstrates workspace entry, shared-document upload/parse, retrieval, cited chat, Search, and Agent retrieval through the native RAGFlow interface. Dataset operations use the selected workspace; team members share its documents; chat and saved Search records are account-private. Other native RAGFlow operations use the configured service identity.
