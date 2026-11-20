# RAGFlow routes inside an agents-memory workspace

**Reviewed:** 2026-11-19 (release rescue, tasks P0-3 and P0-4); native mode 2026-11-20 (P10-8). The gateway forwards only the RAGFlow
routes listed in its route table,
[`extensions/custom_services/langchain_agent/gateway/policy.py`](../../extensions/custom_services/langchain_agent/gateway/policy.py)
(`RULES`). Every other RAGFlow route returns 403 `ROUTE_NOT_ALLOWED` without an upstream call.
Dispatch lives in
[`gateway/app.py`](../../extensions/custom_services/langchain_agent/gateway/app.py).

## Why deny by default

On 2026-11-17 the gateway passed every native RAGFlow API through once a workspace session
existed, calling RAGFlow with the deployment's single service key. The 2026-11-19 review
reproduced a service-token read and mint (`/system/tokens`) and a removed member's download of a
team file through that path. Those families run as the shared RAGFlow service identity, not as
the workspace, so they cannot be scoped. The table is now an allowlist: a route is forwarded only
when a rule names it, and each rule carries a scope check.

## Check order

For every `/api/*` and `/v1/*` request:

1. `classify(method, api_path_for(path))`. A `deny` result answers 403 `ROUTE_NOT_ALLOWED` with
   no upstream call. `OPTIONS`, every `/v1/*` path and every non-canonical path (`//`, a trailing
   `/`, `.` or `..` segments, backslash, NUL, or a `%` left after one decode) are denied. Paths are
   case-sensitive, so `/Datasets/ID` matches no rule.
2. A `public` route (`GET /language`) is forwarded without `Authorization` and without a session.
3. No workspace cookie: 401 `NO_SESSION`.
4. Live membership: `current_workspace_session` asks the platform for the caller's workspace
   directory on every request. Concurrent requests for one key share a single in-flight lookup,
   and no result is reused after it completes. A lost membership answers 403 `OUTSIDE_WORKSPACE`
   and drops the session; the next request is 401 `NO_SESSION`. The session takes `dataset_id`
   from the live directory row, so a dataset rebind keeps the session (P10-8).
5. `PATCH /users/me` is answered locally and never forwarded. A body of exactly `{"language"}`
   sets the `am_ui_language` cookie (`en` to en, `zh` or `zh-Hans` to zh, anything else deletes
   it) and returns `{"code": 0, "data": true}`. Any other body is 403 `ROUTE_NOT_ALLOWED`.
6. The workspace route (`gateway/tenant_tokens.py`, see "Native mode"): `native`, `legacy` or
   `preparing`. `preparing` answers 503 `WORKSPACE_PREPARING` with `Retry-After: 5` and no
   upstream call.
7. The rule's `authorize_<scope>` function (`gateway/datasets.py` or `gateway/ownership.py`)
   applies its check (below and in "Restrictions inside allowed families").
8. `forward` calls RAGFlow with the workspace's own token in native mode and with the server-held
   service key (`RAGFLOW_API_KEY`) only in legacy mode. The browser's cookie and `Authorization`
   header are never forwarded.

Gateway errors on `/api/*` and `/v1/*` use RAGFlow's `{code, message, data}` shape plus
`error: {code, message, details: {method, path}, request_id}`. The deny message is "This RAGFlow
feature is not available inside an agents-memory workspace".

## Allowlist

Paths are relative to `/api/v1`, `ID` is `[^/]+`, and the first match wins.

| # | Methods | Path | Scope | Check |
|---|---|---|---|---|
| 1 | GET | `/language` | public | none; no service key |
| 2 | GET, PATCH | `/users/me` | session | GET is scrubbed to the workspace identity; PATCH is local (language only) |
| 3 | GET | `/users/me/models` | session | none |
| 4 | POST | `/auth/logout` | session | answered locally: drops the workspace session |
| 5 | GET | `/system/(version\|config)` | session | none |
| 6 | GET | `/models(/default)?` | session | none |
| 7 | POST | `/documents/upload` | session | chat attachment parser |
| 8 | POST | `/chat/audio/(speech\|transcription)` | session | none |
| 9 | POST | `/(retrieval\|datasets/search)` | retrieval | body `dataset_ids` pinned to the session dataset; see restrictions |
| 10 | POST | `/datasets/ID/search` | retrieval | `ID` must be the session dataset; see restrictions |
| 11 | POST | `/chat/(mindmap\|recommendation)` | retrieval | mindmap body `kb_ids` pinned to the session dataset; see restrictions |
| 12 | GET | `/datasets` | dataset | `id`/`ids` query pinned to the session dataset; bracketed keys (`id[]`) are dropped |
| 13 | GET | `/datasets/(tags/aggregation\|metadata/flattened)` | dataset | `dataset_ids` query pinned; any foreign value (repeated or `dataset_ids[]`) is denied |
| 14 | DELETE | `/datasets/ID` | deny | the workspace dataset is managed by the workspace lifecycle |
| 15 | any but OPTIONS | `/datasets/ID(/...)?` | dataset | `ID` must be the session dataset; see restrictions for `PUT /datasets/ID` and `type=web` |
| 16 | GET | `/documents/images/ID` | owned_doc | image must belong to a document of the session dataset |
| 17 | GET | `/documents/ID(/preview)?` | owned_doc | document must belong to the session dataset |
| 18 | GET | `/thumbnails` | owned_doc | every `doc_ids` and `doc_ids[]` value must belong to the session dataset, and at least one is required |
| 19 | POST | `/documents/ingest` | owned_doc | every `doc_ids` entry must belong to the session dataset |
| 20 | GET, POST | `/chats` | owned_chat | list filtered by the account owner marker; create marks the owner |
| 21 | POST | `/chats/ID/completions` | deny | legacy completion path |
| 22 | GET, POST, PUT, PATCH, DELETE | `/chats/ID(/...)?` | owned_chat | chat must carry the caller's owner marker and only accessible datasets; nested body ids checked |
| 23 | POST | `/chat/completions` | owned_chat | body `chat_id` owner-checked |
| 24 | POST | `/openai/ID/chat/completions` | owned_chat | `ID` owner-checked |
| 25 | GET, POST | `/searches` | owned_search | list filtered by owner marker; create pinned to the session dataset |
| 26 | GET, PUT, DELETE | `/searches/ID` | owned_search | owner marker and session dataset |
| 27 | POST | `/searches/ID/completions?` | owned_search | owner marker and session dataset |

## Restrictions inside allowed families

Added by P0-4. Each row is enforced before any RAGFlow call and covered in
`tests/test_gateway_scopes.py`.

| Route | Restriction | Failure |
|---|---|---|
| `GET /thumbnails` | every `doc_ids` and `doc_ids[]` value is a document of the session dataset; an empty set is refused | 403 `OUTSIDE_WORKSPACE` |
| `POST /retrieval`, `/datasets/search`, `/chat/mindmap` | the `policy.RETRIEVAL_PIN_FIELDS` field (`dataset_ids`, or `kb_ids` for mindmap) is pinned to `[session dataset]`; a foreign value is refused | 403 |
| `POST /datasets/ID/search` | `ID` equals the session dataset | 403 |
| every retrieval route | a non-empty `search_id` must be the caller's saved search on the session dataset (`personal_search_details`); a non-empty `chat_id` must be the caller's chat (`personal_chat_details`) | 403 |
| retrieval and search bodies (create, update, completion) | `datasets.referenced_dataset_ids(body)` (every `kb_ids`, `dataset_ids`, `kb_id`, `dataset_id` at any depth, including `search_config.kb_ids` and a top-level `kb_ids`) is a subset of `{session dataset}` | 403 |
| chat bodies (`/chats*`, `/chat/completions`, `/openai/ID/chat/completions`) | `referenced_dataset_ids(body)` is a subset of the caller's accessible datasets | 403 |
| `PUT /datasets/ID` | a body that is not a JSON object is refused; `name` and `permission` are removed before forwarding, so the `agent-memory::<team-id>` binding name and dataset sharing cannot change | 400 for a non-object |
| `POST /datasets/ID/documents?type=web` | any `type` value equal to `web` (case-insensitive) is refused: RAGFlow would fetch an arbitrary URL server-side (SSRF, `ragflow/api/apps/restful_apis/document_api.py:521`) | 403 `ROUTE_NOT_ALLOWED` |
| `GET /datasets` | repeated `id` values are replaced by the session dataset; `id[]` and other bracketed keys are never forwarded | pinned, not refused |

## Identity injection

Platform paths are forwarded with the caller's own `Authorization` header. The gateway adds the
session's credential (`credential_for`, unsealed from `agents_memory.gateway_sessions`) only when
`proxy.may_inject_identity` holds: the request sent `X-AM-Workbench: 1`, sent no `Authorization`
of its own, and its path fully matches `IDENTITY_PATH_RE`:

| Path under `/am/v1/` | Receives the session credential |
|---|---|
| `me`, `workspaces` | yes |
| `keys`, `keys/ID`, `keys/ID/rotate` | yes |
| `teams`, `teams/ID`, `teams/ID/members`, `teams/ID/members/ID`, `teams/ID/transfer`, `teams/ID/retention`, `teams/ID/retention/runs` | yes |
| `tools/<name>` (`[a-z_]+`) | yes |
| `auth/*`, anything else under `/am/v1/` | no |
| every root alias (`/teams`, `/keys`, `/memory/tools/*`, ...) | no |

A cross-site form and the RAGFlow SPA cannot add `X-AM-Workbench`, so they never act as the user.
A platform 401 on an injected call deletes the session row and answers 401 `NO_SESSION`.
Residual risk: script running in the gateway origin (an XSS in the Workbench or the RAGFlow
SPA) can set the header and act as the signed-in user on these paths until the session ends; the
Workbench CSP (`script-src 'self'`) and the HttpOnly, SameSite=Strict cookie limit that exposure
but do not remove it.

## Denied families

`policy.DENIED_FAMILIES` holds one `(method, path)` probe per family below; the gateway tests
(`tests/test_gateway_scopes.py`) assert each returns 403 `ROUTE_NOT_ALLOWED` with no RAGFlow call.

| Family | Reason |
|---|---|
| `/system/tokens*` | mints and lists RAGFlow API keys for the shared service identity |
| `/tenants*` | RAGFlow tenant membership is service-wide, not per workspace |
| `/providers*`, `PATCH /models/default` | model-provider credentials and defaults are service-wide |
| `/connectors*` | data-source credentials are service-wide |
| `/mcp/*` | MCP server definitions and credentials are service-wide |
| `/file/*` | legacy file-manager routes; the `/files*` family is forwarded natively only (see "Native mode") |
| `/document/*` | legacy document routes take no dataset and bypass the ownership check |
| `/agents_openai/*`, `/agents/ID/webhook*`, `POST /agents/test_db_connection` | OpenAI-compatible agent endpoint skips the owner check; webhooks are anonymous triggers; the DB probe connects server-side to any host |
| `/agents*`, `/memories*`, `/messages*` in legacy sessions | on the shared tenant they run as the service identity; forwarded natively only (see "Native mode") |
| `/chats_openai/*`, `/chatbots/*`, `/searchbots/*` | embed and OpenAI-compatible endpoints skip the owner check |
| `/dify/retrieval` | external retrieval over any dataset id |
| `/admin/*` | RAGFlow system administration |
| `/skills/*` | skill files are service-wide |
| `/compilation-template*`, `/pipelines*` | templates and pipelines are service-wide |
| `POST /datasets`, `DELETE /datasets`, `DELETE /datasets/ID` | the workspace dataset is created and deleted by the workspace lifecycle |
| `PATCH /users/me/models`, `/tasks*`, `/langfuse*`, `/agentbots/*` | tenant-wide model defaults, task control and tracing credentials stay with the operator |
| `/v1/*` | legacy API surface, not reviewed |

## Native mode

Added by P10-8. Each workspace has a row in `agents_memory.ragflow_tenants` (P10-2) whose sealed
token belongs to the workspace's own RAGFlow tenant. `TenantTokens.route_for` reads that row by
primary key on every request (never cached; only the decrypted token is cached by a digest of the
sealed value), so a status change is seen by the next request.

| Tenant status | Directory `dataset_id` | GET, HEAD | Other methods |
|---|---|---|---|
| `active` | any | native | native |
| `migrating` | set | legacy | preparing (write freeze) |
| other or no row | set | legacy | legacy |
| other or no row | null | preparing | preparing |
| `retiring`, `retired` | any | preparing | preparing |

- **native:** forwarded with the workspace token. The `dataset`, `owned_doc` and `retrieval`
  scopes drop the shared-tenant pins (the tenant holds only this workspace's datasets and
  documents). `PUT /datasets/ID` still drops `name`, `permission` and `connectors`, and
  `?type=web` uploads stay denied. `owned_chat` and `owned_search` keep the owner-marker check
  only in team sessions, over path ids and the body ids `chat_id` (`/chat/completions`) and
  `search_id` (`/chat/mindmap`, `/chat/recommendation`); a personal tenant has one owner.
- **legacy:** unchanged shared-tenant behavior on the service key, until P10-12 retires it.
- **preparing:** 503 `WORKSPACE_PREPARING`, `Retry-After: 5`, no upstream call. The service key
  is never used for an unready scope.
- An `active` row while the gateway has no key ring (`AM_RAGFLOW_TOKEN_KEYS`) answers 503
  `RAGFLOW_UNAVAILABLE` with `details.reason = "token_keys_missing"`; it never falls back to the
  service key.

### Tenant rows

Forwarded only when the route is `native`; `ownership.authorize_tenant` answers 403
`ROUTE_NOT_ALLOWED` in legacy sessions. Each family is tenant-checked by RAGFlow itself:

| Methods | `path_regex` | RAGFlow tenant check |
|---|---|---|
| GET, POST, PUT, DELETE | `/agents(?:/.+)?` | `UserCanvasService.accessible(agent_id, tenant_id)` before each agent read, run or update (`ragflow/api/apps/restful_apis/agent_api.py`); lists use `get_by_tenant_ids`; agent Retrieval and Message components keep only the canvas tenant's dataset and memory ids (P10-1) |
| GET, POST, PUT, DELETE | `/memories(?:/.+)?` | `_require_memory_access` and `_filter_accessible_memories` compare `memory.tenant_id` with the caller (`ragflow/api/apps/services/memory_api_service.py`) |
| GET, POST, PUT, DELETE | `/messages(?:/.+)?` | the same memory checks; `POST /messages` gets `user_id` replaced by the session account id at the gateway |
| GET, POST, DELETE | `/files(?:/.+)?` | `add_tenant_id_to_kwargs` scopes every file call to the caller's root folder (`file_api.py`, `file_api_service.py`); `link-to-datasets` checks `check_file_team_permission` and `check_kb_team_permission` (`file2document_api.py`) |
| GET | `/workspace-files/[^/]+/versions` | `check_file_team_permission(file, current_user.id)` (`file_commit_api.py`) |

Probes: `policy.TENANT_FAMILIES` (403 in legacy sessions, `tests/test_gateway_scopes.py`;
forwarded with the workspace token in native sessions, `tests/test_gateway_native.py`).
Webhooks and `POST /agents/test_db_connection` match deny rows placed before the tenant rows.
Every other denied family above stays denied in both modes (`policy.DENIED_FAMILIES`,
`tests/test_gateway_native_inventory.py`). The provisioned tenants join no RAGFlow team, so the
"joined tenant" branches of these checks never widen access.

**`tag_kb_ids`:** a dataset's `parser_config.tag_kb_ids` names tag datasets by id and is not
tenant-checked on `PUT /datasets/ID`. The task executor reads tags through the tenant's own index
(`settings.retriever.all_tags_in_portion(tenant_id, kb_ids, ...)` in
`ragflow/rag/svr/task_executor.py`), so a foreign id yields no tags; the residual gap is the tag
cache keyed by dataset ids only (`get_tags_from_cache`). The document migration (P10-9) remaps
`tag_kb_ids` through its items or drops them.

## Tenancy decision (ARCH-02)

The deployment keeps one shared RAGFlow tenant behind this allowlist: every workspace's dataset,
chat and search lives under the same service identity, and the gateway's scope checks separate
them. Per-workspace RAGFlow tenants are the documented end state, scheduled in phase P10 of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md).

## Page-by-page effect

| RAGFlow page family | Behavior inside a workspace |
|---|---|
| `/datasets`, `/dataset/*/:id` | The selected workspace dataset only: files, chunks, settings, retrieval test, graph and logs. |
| `/chats`, `/chat/:id` | Account-private chats over accessible datasets; attachments use `/documents/upload`. |
| `/searches`, `/search/:id` | Account-private saved searches pinned to the selected dataset. |
| `/agents*`, `/memories`, `/files` | Native sessions: the workspace tenant's own agents, memories and files (the navbar entries return with P10-13). Legacy sessions: refused with 403. |
| `/user-setting/*` (API, model, MCP, data source, team), `/admin*`, `/skills` | Refused with 403; the page shows a permission message. |
| `/login*` | Returns to the agents-memory Workbench. |
