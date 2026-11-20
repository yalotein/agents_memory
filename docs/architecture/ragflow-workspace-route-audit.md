# RAGFlow routes inside an agents-memory workspace

**Reviewed:** 2026-11-19 (release rescue, tasks P0-3 and P0-4). The gateway forwards only the RAGFlow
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
   and no result is reused after it completes. A lost membership or a changed dataset binding
   answers 403 `OUTSIDE_WORKSPACE` and drops the session; the next request is 401 `NO_SESSION`.
5. `PATCH /users/me` is answered locally and never forwarded. A body of exactly `{"language"}`
   sets the `am_ui_language` cookie (`en` to en, `zh` or `zh-Hans` to zh, anything else deletes
   it) and returns `{"code": 0, "data": true}`. Any other body is 403 `ROUTE_NOT_ALLOWED`.
6. The rule's `authorize_<scope>` function (`gateway/datasets.py` or `gateway/ownership.py`)
   applies its check (below and in "Restrictions inside allowed families").
7. `forward` calls RAGFlow with the server-held service key (`RAGFLOW_API_KEY`). The browser's
   cookie and `Authorization` header are never forwarded.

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
| `/files*`, `/file/*` | the global file manager spans every workspace's files |
| `/document/*` | legacy document routes take no dataset and bypass the ownership check |
| `/agents*`, `/agents_openai/*` | RAGFlow Agents run as the service identity over any dataset |
| `/memories*`, `/messages*` | RAGFlow's internal Agent memory is service-wide (distinct from agents-memory) |
| `/chats_openai/*`, `/chatbots/*`, `/searchbots/*` | embed and OpenAI-compatible endpoints skip the owner check |
| `/dify/retrieval` | external retrieval over any dataset id |
| `/admin/*` | RAGFlow system administration |
| `/skills/*` | skill files are service-wide |
| `/compilation-template*`, `/pipelines*` | templates and pipelines are service-wide |
| `POST /datasets`, `DELETE /datasets/ID` | the workspace dataset is created and deleted by the workspace lifecycle |
| `/v1/*` | legacy API surface, not reviewed |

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
| `/agents*`, `/memories`, `/files`, `/user-setting/*` (API, model, MCP, data source, team), `/admin*`, `/skills` | Refused with 403; the page shows a permission message. |
| `/login*` | Returns to the agents-memory Workbench. |
