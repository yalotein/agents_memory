# RAGFlow routes inside an agents-memory workspace

This page lists which RAGFlow API routes the agents-memory gateway lets through when a
person works inside a workspace, and why. Read it before you open a new RAGFlow route to
members, or when you need to explain why a RAGFlow page answers "permission denied".

**Last reviewed:** 2026-11-20, for the 0.3.0 release (history in the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md) and the
[0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md)).

## Terms used on this page

- The **gateway** is the web server people use in the browser. It serves the Workbench and
  RAGFlow's pages, and forwards RAGFlow API calls.
- A **workspace** is where a person's or a team's documents and memories live.
- A **workspace session** is the cookie the gateway sets when you open a workspace in the
  Workbench. A *personal session* is in your own workspace; a *team session* is in a team's.
- A RAGFlow **tenant** is a private space inside RAGFlow. Every workspace has its own tenant,
  and the gateway calls RAGFlow with that tenant's token.
- An **owner marker** records which account created a chat or saved search, so team members
  each see only their own.

## The rule: deny by default

The gateway forwards only the RAGFlow routes listed in its route table,
[`agents_memory/platform/gateway/policy.py`](../../agents_memory/platform/gateway/policy.py)
(`RULES`). Every other RAGFlow route returns 403 `ROUTE_NOT_ALLOWED` without calling
RAGFlow. The dispatch code is in
[`gateway/app.py`](../../agents_memory/platform/gateway/app.py).

Why: on 2026-11-17 the gateway passed every RAGFlow API call through once a workspace
session existed, using the deployment's single RAGFlow service key. The 2026-11-19 review
showed that a member could read and mint service tokens (`/system/tokens`), and that a
removed member could still download a team file. Those calls ran as the shared service
identity, so they could not be limited to one workspace. Today every workspace runs on its
own RAGFlow tenant and the gateway holds no service key, but the allowlist stays: a route
is forwarded only when a rule names it, and each rule carries a scope check.

## Check order

For every `/api/*` and `/v1/*` request, the gateway checks in this order:

1. **Is the route allowed?** `classify(method, api_path_for(path))` finds the rule. A `deny`
   result answers 403 `ROUTE_NOT_ALLOWED` with no call to RAGFlow. These are always denied:
   `OPTIONS`, every `/v1/*` path, and every non-canonical path (`//`, a trailing `/`, `.` or
   `..` segments, a backslash, a `%` left after one decode, a decoded `?`, `#` or `;`, or any
   control character or space). Paths are case-sensitive, so `/Datasets/ID` matches no rule.
   The upstream URL is built from the re-quoted path, so a decoded character cannot start a
   new query upstream.
2. **Public routes.** A `public` route (`GET /language`) is forwarded without
   `Authorization` and without a session.
3. **Is there a session?** No workspace cookie: 401 `NO_SESSION`.
4. **Is the caller still a member?** `current_workspace_session` asks the platform for the
   caller's workspace list on every request. Concurrent requests for one key share a single
   lookup, and no result is reused after it completes. A lost membership answers 403
   `OUTSIDE_WORKSPACE` and drops the session; the next request gets 401 `NO_SESSION`. The
   session takes `dataset_id` from the live list, so rebinding a dataset keeps the session.
5. **Language changes.** `PATCH /users/me` is answered by the gateway and never forwarded. A
   body of exactly `{"language"}` sets the `am_ui_language` cookie (`en` to en, `zh` or
   `zh-Hans` to zh, anything else deletes it) and returns `{"code": 0, "data": true}`. Any
   other body is 403 `ROUTE_NOT_ALLOWED`.
6. **Is the workspace ready?** The workspace route (`gateway/tenant_tokens.py`, see
   [Native mode](#native-mode)) is `native` or `preparing`. `preparing` answers 503
   `WORKSPACE_PREPARING` with `Retry-After: 5` and no call to RAGFlow.
7. **The rule's own check.** The rule's `authorize_<scope>` function (`gateway/datasets.py`
   or `gateway/ownership.py`) applies its check (below and in
   [Restrictions inside allowed families](#restrictions-inside-allowed-families)).
8. **Forward.** `forward` calls RAGFlow with the workspace's own token. The gateway reads no
   RAGFlow service key (`RAGFLOW_API_KEY`). The browser's cookie and `Authorization` header
   are never forwarded.

Gateway errors on `/api/*` and `/v1/*` use RAGFlow's `{code, message, data}` shape plus
`error: {code, message, details: {method, path}, request_id}`. The deny message is "This
RAGFlow feature is not available inside an agents-memory workspace".

## Allowlist

Paths are relative to `/api/v1`, `ID` stands for `[^/]+`, and the first match wins. The
**Scope** column names the check:

- `public`: no session needed.
- `session`: any valid workspace session.
- `tenant`: forwarded with the workspace token; RAGFlow itself limits the call to the
  workspace's tenant.
- `dataset`: the dataset must belong to the workspace.
- `owned_chat` and `owned_search`: in team sessions, the chat or saved search must carry the
  caller's owner marker.
- `deny`: always refused.

| # | Methods | Path | Scope | Check |
|---|---|---|---|---|
| 1 | GET | `/language` | public | none; no token |
| 2 | GET, PATCH | `/users/me` | session | GET is scrubbed to the workspace identity; PATCH is local (language only) |
| 3 | GET | `/users/me/models` | session | none |
| 4 | POST | `/auth/logout` | session | answered locally: drops the workspace session |
| 5 | GET | `/system/(version\|config)` | session | none |
| 6 | GET | `/models(/default)?` | session | none |
| 7 | POST | `/documents/upload` | session | chat attachment parser |
| 8 | POST | `/chat/audio/(speech\|transcription)` | session | none |
| 9 | POST | `/(retrieval\|datasets/search)` | tenant | team sessions: body `search_id` and `chat_id` owner-checked |
| 10 | POST | `/datasets/ID/search` | tenant | same as row 9 |
| 11 | POST | `/chat/(mindmap\|recommendation)` | tenant | same as row 9 |
| 12 | GET | `/datasets` | tenant | none; the tenant lists only this workspace's datasets |
| 13 | GET | `/datasets/(tags/aggregation\|metadata/flattened)` | tenant | none |
| 14 | DELETE | `/datasets/ID` | deny | the workspace dataset is managed by the workspace lifecycle |
| 15 | any but OPTIONS | `/datasets/ID(/...)?` | dataset | see restrictions for `PUT /datasets/ID` and `type=web` |
| 16 | GET | `/documents/images/ID` | tenant | RAGFlow checks the image's tenant |
| 17 | GET | `/documents/ID(/preview)?` | tenant | RAGFlow checks the document's tenant |
| 18 | GET | `/thumbnails` | tenant | RAGFlow checks the tenant of every `doc_ids` value |
| 19 | POST | `/documents/ingest` | tenant | RAGFlow checks the tenant of every `doc_ids` entry |
| 20 | GET, POST | `/chats` | owned_chat | list filtered by the account owner marker; create marks the owner |
| 21 | POST | `/chats/ID/completions` | deny | legacy completion path |
| 22 | GET, POST, PUT, PATCH, DELETE | `/chats/ID(/...)?` | owned_chat | team sessions: chat must carry the caller's owner marker; `dataset_ids` must be a list |
| 23 | POST | `/chat/completions` | owned_chat | body `chat_id` owner-checked |
| 24 | POST | `/openai/ID/chat/completions` | owned_chat | `ID` owner-checked |
| 25 | GET, POST | `/searches` | owned_search | team sessions: list filtered by owner marker; create marks the owner |
| 26 | GET, PUT, DELETE | `/searches/ID` | owned_search | team sessions: owner marker |
| 27 | POST | `/searches/ID/completions?` | owned_search | team sessions: owner marker |

The rows for RAGFlow agents, memories, messages and files are `tenant` rows too; they are
listed under [Tenant rows](#tenant-rows).

Personal sessions skip the owner markers (rows 9-11 and 20-27), because a personal tenant
has only one owner.

## Restrictions inside allowed families

Some allowed routes carry extra limits, for things the workspace tenant does not already
enforce. Each one is checked before any call to RAGFlow and is covered in
`tests/test_gateway_scopes.py`.

| Route | Restriction | Failure |
|---|---|---|
| every retrieval route, team sessions | a non-empty `search_id` must be the caller's saved search (`personal_search_details`); a non-empty `chat_id` must be the caller's chat (`personal_chat_details`) | 403 `OUTSIDE_WORKSPACE` |
| chat and search records, team sessions | path and body ids must carry the caller's owner marker; lists are filtered by it | 403 |
| `PUT /datasets/ID` | a body that is not a JSON object is refused; `name`, `permission` and `connectors` are removed before forwarding, so the `agent-memory::<team-id>` binding name and dataset sharing cannot change | 400 for a non-object |
| `POST /datasets/ID/documents?type=web` | any `type` value equal to `web` (case-insensitive) is refused: RAGFlow would fetch an arbitrary URL server-side (SSRF, `ragflow/api/apps/restful_apis/document_api.py:522`) | 403 `ROUTE_NOT_ALLOWED` |
| `GET /datasets`, `GET /datasets/ID` | on a 200 reply with `code` 0, each dataset whose id is a visible dataset of the workspace gets its Postgres name (`GET /am/v1/workspaces/{workspace_id}/datasets`, fetched live per reply with the session credential); the default dataset shows `General` / `通用` in the `am_ui_language` language; other ids keep RAGFlow's name | a platform error is 503 in RAGFlow's `{code, message, data}` shape; RAGFlow's opaque names are never shown |
| `POST /datasets`, `DELETE /datasets`, `DELETE /datasets/ID` | still denied with several datasets per workspace: named datasets are created and deleted only through `/am/v1/workspaces/{workspace_id}/datasets` | 403 `ROUTE_NOT_ALLOWED`, no upstream call |

### Opening a named dataset

`PUT /workbench/session` takes `{workspace_id?, dataset_id?}`. With `dataset_id`, the
gateway first calls `list_documents {workspace_id, dataset_id, limit: 1}` to check it:

- An id outside the workspace's visible datasets answers 404 `NOT_FOUND`
  (`details.object = "dataset"`), and no session is stored.
- On success, the 200 reply and the stored session carry the opened `dataset_id`, and the
  Workbench redirects there.
- A `dataset_id` without `workspace_id`, or one that is not a non-empty string, is 400
  `VALIDATION_ERROR`.

Tests: `tests/test_gateway_datasets.py`.

## Identity injection

The Workbench calls platform routes (`/am/v1/...`) through the gateway. Those calls are
forwarded with the caller's own `Authorization` header. The gateway adds the session's
credential (`credential_for`, unsealed from `agents_memory.gateway_sessions`) only when
`proxy.may_inject_identity` holds: the request sent `X-AM-Workbench: 1`, sent no
`Authorization` of its own, and its path fully matches `IDENTITY_PATH_RE`:

| Path under `/am/v1/` | Receives the session credential |
|---|---|
| `me`, `workspaces` | yes |
| `keys`, `keys/ID`, `keys/ID/rotate` | yes |
| `teams`, `teams/ID`, `teams/ID/members`, `teams/ID/members/ID`, `teams/ID/transfer`, `teams/ID/retention`, `teams/ID/retention/runs` | yes |
| `tools/<name>` (`[a-z_]+`) | yes |
| `auth/*`, anything else under `/am/v1/` | no |
| every root alias (`/teams`, `/keys`, `/memory/tools/*`, ...) | no |

A cross-site form and the RAGFlow pages cannot add `X-AM-Workbench`, so they never act as
the user. A platform 401 on an injected call deletes the session row and answers 401
`NO_SESSION`.

**Remaining risk:** script running in the gateway's origin (for example an XSS bug in the
Workbench or in RAGFlow's pages) can set the header and act as the signed-in user on these
paths until the session ends. The Workbench CSP (`script-src 'self'`) and the HttpOnly,
SameSite=Strict cookie reduce that exposure but do not remove it.

## Denied families

`policy.DENIED_FAMILIES` holds one `(method, path)` example per family below. The gateway
tests (`tests/test_gateway_scopes.py`) check that each returns 403 `ROUTE_NOT_ALLOWED` with
no call to RAGFlow.

| Family | Reason |
|---|---|
| `/system/tokens*` | mints and lists RAGFlow API keys; the workspace token never reaches the browser |
| `/tenants*` | RAGFlow tenant membership is service-wide, not per workspace |
| `/providers*`, `PATCH /models/default` | model-provider credentials and defaults are service-wide |
| `/connectors*` | data-source credentials are service-wide |
| `/mcp/*` | MCP server definitions and credentials are service-wide |
| `/file/*` | legacy file-manager routes; the `/files*` family is a tenant row (see "Native mode") |
| `/document/*` | legacy document routes take no dataset and bypass the ownership check |
| `/agents_openai/*`, `/agents/ID/webhook*`, `POST /agents/test_db_connection` | OpenAI-compatible agent endpoint skips the owner check; webhooks are anonymous triggers; the DB probe connects server-side to any host |
| `/chats_openai/*`, `/chatbots/*`, `/searchbots/*` | embed and OpenAI-compatible endpoints skip the owner check |
| `/dify/retrieval` | external retrieval over any dataset id |
| `/admin/*` | RAGFlow system administration |
| `/skills/*` | skill files are service-wide |
| `/compilation-template*`, `/pipelines*` | templates and pipelines are service-wide |
| `POST /datasets`, `DELETE /datasets`, `DELETE /datasets/ID` | the workspace dataset is created and deleted by the workspace lifecycle |
| `PATCH /users/me/models`, `/tasks*`, `/langfuse*`, `/agentbots/*` | tenant-wide model defaults, task control and tracing credentials stay with the operator |
| `/v1/*` | legacy API surface, not reviewed |

## Native mode

Each workspace has a row in `agents_memory.ragflow_tenants` whose sealed token belongs to
the workspace's own RAGFlow tenant. `TenantTokens.route_for` reads that row by primary key
on every request. The row is never cached; only the decrypted token is cached, keyed by a
digest of the sealed value. So a status change takes effect on the next request.

| Tenant status | Route |
|---|---|
| `active` | native |
| any other status, or no row | preparing |

- **native:** forwarded with the workspace token. The tenant holds only this workspace's
  datasets and documents, so the gateway does not pin dataset or document ids.
  `PUT /datasets/ID` still drops `name`, `permission` and `connectors`, and `?type=web`
  uploads stay denied. `owned_chat`, `owned_search` and the retrieval rows keep the
  owner-marker check only in team sessions, over path ids and the body ids `chat_id` and
  `search_id`; a personal tenant has one owner.
- **preparing:** 503 `WORKSPACE_PREPARING`, `Retry-After: 5`, no call to RAGFlow. This covers
  an old shared-tenant binding, a migration in progress and a rolled-back workspace
  (`ragflow_tenants_cli rollback`) until it is migrated again.
- An `active` row while the gateway has no readable key ring (`AM_RAGFLOW_TOKEN_KEYS`)
  answers 503 `RAGFLOW_UNAVAILABLE` with `details.reason = "token_keys_missing"`, and
  `/healthz` names `token_keys` as failed.

### Tenant rows

These rows are forwarded with the workspace token by `ownership.authorize_tenant`, and
RAGFlow checks the tenant itself:

| Methods | `path_regex` | RAGFlow tenant check |
|---|---|---|
| GET, POST, PUT, DELETE | `/agents(?:/.+)?` | `UserCanvasService.accessible(agent_id, tenant_id)` before each agent read, run or update (`ragflow/api/apps/restful_apis/agent_api.py`); lists use `get_by_tenant_ids`; agent Retrieval and Message components keep only the canvas tenant's dataset and memory ids |
| GET, POST, PUT, DELETE | `/memories(?:/.+)?` | `_require_memory_access` and `_filter_accessible_memories` compare `memory.tenant_id` with the caller (`ragflow/api/apps/services/memory_api_service.py`) |
| GET, POST, PUT, DELETE | `/messages(?:/.+)?` | the same memory checks; `POST /messages` gets `user_id` replaced by the session account id at the gateway |
| GET, POST, DELETE | `/files(?:/.+)?` | `add_tenant_id_to_kwargs` scopes every file call to the caller's root folder (`file_api.py`, `file_api_service.py`); `link-to-datasets` checks `check_file_team_permission` and `check_kb_team_permission` (`file2document_api.py`) |
| GET | `/workspace-files/[^/]+/versions` | `check_file_team_permission(file, current_user.id)` (`file_commit_api.py`) |

The other tenant rows rely on guards added to the vendored RAGFlow code, which check the
tenant of every document, image and thumbnail id:

- `/(?:retrieval|datasets/search)`, `/datasets/[^/]+/search` and `/chat/(?:mindmap|recommendation)`:
  RAGFlow resolves `dataset_ids`/`kb_ids` within the caller's tenant; in team sessions the
  body `search_id` and `chat_id` are owner-checked at the gateway.
- `/datasets` and `/datasets/(?:tags/aggregation|metadata/flattened)`: listed by the
  caller's tenant.
- `/documents/images/[^/]+`, `/documents/[^/]+(?:/preview)?`, `/thumbnails` and `/documents/ingest`:
  tenant-checked document and image ids.

Tests: `tests/test_gateway_native.py` and `tests/test_gateway_no_service_key.py` (every
forward carries the workspace token). Webhooks and `POST /agents/test_db_connection` match
deny rows placed before the tenant rows. Every other denied family above stays denied
(`policy.DENIED_FAMILIES`, `tests/test_gateway_native_inventory.py`). The provisioned
tenants join no RAGFlow team, so the "joined tenant" branches of these checks never widen
access.

**`tag_kb_ids`:** a dataset's `parser_config.tag_kb_ids` names tag datasets by id, and
`PUT /datasets/ID` does not check their tenant. The task executor reads tags through the
tenant's own index (`settings.retriever.all_tags_in_portion(tenant_id, kb_ids, ...)` in
`ragflow/rag/svr/task_executor.py`), so a foreign id yields no tags. The remaining gap is
the tag cache, which is keyed by dataset ids only (`get_tags_from_cache`). The document
migration to per-workspace tenants remaps `tag_kb_ids` through its items or drops them.

## Tenancy decision

Every personal and team workspace has its own RAGFlow tenant
(`agents_memory.ragflow_tenants`), created by the provisioner superuser on the loopback
admin server. The gateway and the platform's document calls use only that tenant's sealed
token. The RAGFlow service key (`RAGFLOW_API_KEY`) stays with the platform for the hidden
memory datasets only; the gateway does not receive it. Operator guide:
[RAGFlow tenants](../usage/ragflow-tenants.md).

### History

Until 0.3.0 the deployment kept one shared RAGFlow tenant behind this allowlist. Every
workspace's datasets, chats and searches lived under the same service identity, so the
gateway had to:

- pin dataset ids (`RETRIEVAL_PIN_FIELDS`, the `id`/`ids` and `dataset_ids` query pins);
- check document ownership by paging the session dataset (`owned_doc`);
- filter chats by owner markers across every account.

0.3.0 first added native mode beside the shared path, then removed the shared path once
`ragflow_tenants_cli status --json` reported `legacy` 0.

## Page-by-page effect

| RAGFlow page family | Behavior inside a workspace |
|---|---|
| `/datasets`, `/dataset/*/:id` | The workspace tenant's datasets: files, chunks, settings, retrieval test, graph and logs. |
| `/chats`, `/chat/:id` | Team workspaces: account-private chats; personal workspaces: the owner's chats. Attachments use `/documents/upload`. |
| `/searches`, `/search/:id` | Team workspaces: account-private saved searches; personal workspaces: the owner's searches. |
| `/agents*`, `/memories`, `/files` | The workspace tenant's own agents, memories and files, with their navbar entries. |
| `/user-setting/*` (API, model, MCP, data source, team), `/admin*`, `/skills` | Refused with 403; the page shows a permission message. |
| `/login*` | Returns to the agents-memory Workbench. |
