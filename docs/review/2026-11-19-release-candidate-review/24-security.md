# 24 · Security and team isolation

**Lens:** gateway passthrough / RAGFlow route enumeration, service-credential exposure, dataset binding integrity, session handling and cookie flags, CSRF / open redirect / XSS, workspace_id spoofing (MCP/HTTP), annotation visibility and delete, team owner gates, network exposure (compose), DB defense in depth (RLS), security test coverage
**Score:** **3.2 / 10**
**Bottom line:** The agents-memory core is isolated correctly: the workspace selector is checked against live membership, the SQL is scoped by tenant, team-admin routes are owner-gated, and annotations can only be deleted by their author. The web gateway undoes that isolation. Any member holding a valid workspace cookie reaches almost the whole RAGFlow API under the shared service credential. That includes the global file manager, which holds every team's uploaded documents (read, download, delete), legacy /api/v1/file/* and /document/get/* aliases that skip the dataset check, shared agents that can retrieve from any dataset, and the service tenant's own API tokens and settings at /system/tokens, /providers, /tenants/*/users and /mcp/servers. Do not run a multi-team pilot or expose the gateway beyond localhost until the passthrough default becomes an allowlist.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).


---

## Security review: team isolation (branch codex/agents-memory-release-2026-11-17 @ 0e8de3a)

### Scope
I read all of `extensions/custom_services/langchain_agent/web_gateway.py`, plus `web_admin.py`, the team and auth routes in `app.py`, `extensions/memory/server.py` (KeyResolver, `resolve_workspace`, `_guard`), `annotations.py`, `teams.py`/`retention.py` owner gates, `web_api.py`, `ragflow_index.py` dataset binding, the migrations, `web/app.js`, both platform compose files, and the RAGFlow v0.27.2 route tables under `ragflow/api/apps/restful_apis/*` and `backward_compat.py`. I ran `tests/test_web_gateway.py` (13 passed). I did not start any servers; the "first_check" items are for live reproduction by the coordinator.

### What is good
- **Workspace selector cannot be spoofed.** `server.py:204-219`: "A supplied id never grants access". Personal keys can select a team only with a live `memberships` row, and team keys stay in their own team.
- **Annotations are correct.** `annotations.py:265-268` scopes listing by tenant, dataset and document with `visibility = 'team' OR author_user_id = :author_user_id`, and `:320-323` makes delete author-only.
- **Team admin is owner-gated with uniform 404s**: `app.py:474-489` `_team_owner_or_404`, and `retention.py:188-197` reads the owner role inside the same transaction.
- **Credentials only in headers**: `web_api.py:125-127` rejects `api_key` in the body.
- **Safe defaults**: `docker-compose.platform.yml:61,85` bind to 127.0.0.1, the static path guard is at `web_gateway.py:1035-1037`, `/users/me` is scrubbed at `:964-971`, and `app.js` has no `innerHTML` sinks.

### Findings (worst first)

**SECU-01 Critical: the passthrough default exposes every team's documents.** `web_gateway.py:862-871`: "pass native RAGFlow operations through by default". Only `/datasets/`, `/chunks/`, `/documents/`, `/chats*` and `/searches*` are checked, and everything else gets `Bearer {ragflow_api_key}` (`:878`). RAGFlow stores every dataset upload in the service tenant's file manager (`document_api.py:601 FileService.add_file_from_kb`). So `GET /api/v1/files` followed by `GET /api/v1/files/<id>` downloads team B's originals, `/api/v1/file/rm` deletes them, and `/api/v1/files/link-to-datasets` plants files in team B's corpus. The backward-compat aliases `/api/v1/document/get/<doc_id>` (`backward_compat.py:580`) and `/api/v1/chats_openai/<id>/chat/completions` (`:108`; it does not start with `/chats/`) skip the existing scoping checks.

**SECU-02 Critical: members can take over the service tenant.** `system_api.py:278-322` `GET /system/tokens` returns the service tenant's full API tokens, and `:396` DELETE revokes them, which takes RAGFlow down for every team. `tenant_api.py:60` lets a member add any RAGFlow account to the service tenant. `/providers`, `/models/default`, `/mcp/servers`, `/connectors`, `/agents/test_db_connection` (SSRF) and `/system/config/log` are all reachable. The route audit documents this as intended (`ragflow-workspace-route-audit.md:50,53`).

**SECU-03 High: the dataset binding can be hijacked by renaming.** `ragflow_index.py:207-208` binds a workspace to its dataset by the name `agent-memory::<tenant>`. The gateway allows PUT on the bound dataset (`web_gateway.py:441-446`), and RAGFlow allows renaming to any unused name (`dataset_api_service.py:373-376`). A member can take the name of a teammate's personal workspace before that teammate has a corpus. The process-local cache keeps the attacker's team on the same dataset id, so the victim's private uploads become visible to the attacker's team. PLAUSIBLE; needs a live check.

**SECU-04 High: agents and memories are shared across teams.** `route-audit.md:47-48`: "pass through at the shared RAGFlow service-tenant scope". An agent's Retrieval node can name any `kb_id`, and any team can edit, delete or run any other team's agents.

**SECU-05 Medium: the cookie overrides the caller's credential.** `web_gateway.py:794-797` unconditionally sets `headers["authorization"]` from the cookie session for `/teams`, `/invites/` and `/memory/`. On a shared browser, user B's Workbench actions run as user A.

**SECU-06 Medium: unbounded session store holding raw keys.** `:145`, `:333-340`: there is no sweep or cap, so a logged-in user can grow memory without limit, sessions break with more than one worker, and the cookie can drive `/memory/tools` from any script on the origin.

**SECU-07 Medium: vendored RAGFlow ports are published on all interfaces.** `ragflow/docker/docker-compose.yml:43-48` has no host IP, so a token leaked through SECU-02 works directly from the LAN.

**SECU-08 Medium: the isolation boundary has no tests.** `tests/test_web_gateway.py` has 13 tests and none of them sets `am_workspace_session`.

**SECU-09 Low: CSRF protection is SameSite=lax only.** `:292` `request.json()` ignores Content-Type, RAGFlow falls back to form bodies (`api_utils.py:83-85`), and there is no Origin check. Same-site origins (other localhost ports, sibling subdomains) can therefore send cookie-bearing POSTs.

**SECU-10 Low: no RLS.** `0001_initial.sql:8-11`; all isolation is in application SQL.

### Lead verification
| Lead | Verdict | Note |
|---|---|---|
| L4 passthrough | **Confirmed, extended** | Enumerated the routes: `/files*`, `/file/*`, `/document/get`, `/chats_openai`, `/agents*`, `/memories*`, `/system/tokens`, `/tenants/*/users`, `/providers`, `/mcp/servers` are all forwarded with the service key. `/documents/upload` only stores a blob in service storage (URL fetch goes through `assert_url_is_safe`) and takes no kb id, so it is low impact. `/datasets/{own}/search` is safe because RAGFlow overwrites `dataset_ids` from the path. |
| L5 in-process sessions | **Confirmed, extended** | The key is also injected over the caller's own Authorization header (SECU-05), and there is no eviction (SECU-06). |
| L9 workbench | Partly confirmed | No XSS sinks in app.js; the redirect comes from the server (`result.redirect`), so it is not an open redirect. |
| Annotation delete by non-author | **Refuted** | Author-only predicate at `annotations.py:323`. |
| workspace_id spoofing | **Refuted** | `server.py:204-219`. |
| Team admin by non-owner | **Refuted** | `_team_owner_or_404`; web_admin retention PUT is owner-gated in `retention.py`. |
| Language cookie injection into index.html | **Refuted** | Mapped to a fixed `zh-Hans`/`en` set (`:78-83`). |
| L1-L3, L6-L8, L10-L12 | Not re-run | Outside the security dimension. |

### Recommendations
1. Change the gateway to an explicit allowlist, add deny tests first, and rotate the service RAGFlow key.
2. Reject `name` on dataset PUT now and store the tenant-to-dataset binding in Postgres.
3. Inject the session key only when the request has no Authorization header; limit and sweep sessions.
4. Bind RAGFlow ports to loopback or the private network only.
5. Add an Origin check on mutating requests.
6. Correct `ragflow-workspace-route-audit.md`, which currently presents service-tenant sharing as acceptable.

**Must not be exposed past localhost in this release:** the gateway on `:18081` (any member becomes service admin), RAGFlow `:80/:443/:9380/:9381/:9382`. The platform on `:18080` is acceptable behind TLS.

### What this role would do first
Write a failing session-aware test asserting `GET /api/v1/files` and `GET /api/v1/system/tokens` return 403. Then change `route()`'s fallthrough at `web_gateway.py:862-878` from forward to deny with an allowlist of the already-scoped paths, and rotate the RAGFlow service key, because every past workspace member could have read it.
