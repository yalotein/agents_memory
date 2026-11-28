# Component status

This page says, for each part of agents-memory, what it is, whether it works today and where
its code lives. Read it before you trust any other design doc: design pages describe intent,
and this page describes the code in this repository. It is current for **version 0.3.1,
updated 2026-11-21**.

The status words are explained in the [architecture README](README.md#status-words):
**Working**, **Partial**, **Not in this checkout** and **Vendored** (copied from upstream
RAGFlow). The [release history](#release-history) at the end keeps the dated status notes.
Older reviews and test counts, such as the
[2026-06-17 production-readiness review](../review/2026-06-17-production-readiness/README.md),
are records of their date, not current results; read them together with the later fixes.

## The current release

`pyproject.toml` is at version 0.3.1, a small follow-up to 0.3.0 tagged `v0.3.1` locally on
2026-11-21 after the full local gate and two acceptance passes in a row
([0.3.1 changelog](../changelogs/2026-11-21-release-0.3.1.md)). It fixed a document migration
bug that could drop a user file named like `<uuid>.txt`, made the documented operator
retention command work under row-level security, added the `am_maint` maintenance role,
retries a briefly failing model setup once, hides two settings that members cannot use, and
checks test coverage across all test steps combined.

0.3.0 itself was tagged on 2026-11-21 too. The full local gate
(`scripts/gate_local.sh`) passed, the live acceptance suite passed 10 of 10 scenarios twice in a
row with nothing left behind, on commit `89b3d9b`, and the release was tagged `v0.3.0` locally
([release exit](../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21)).

What 0.3.0 changed for anyone upgrading:

- **Old names are gone.** Every 0.2 alias was removed. Old root HTTP routes and gateway `POST`s
  answer 404, retired MCP tool names are unknown tools, unexpected arguments are rejected with
  `VALIDATION_ERROR`, and old CLI and Skill spellings exit with code 2.
- **One tenant per workspace.** Each personal and team workspace has its own private space
  (*tenant*) in RAGFlow.
- **Several datasets per workspace**, **row-level security** in Postgres, and **annotations
  inside RAGFlow's document viewer**.
- **The platform package lives at `agents_memory/platform/`**, with no compatibility shim.

Operator steps are in [Upgrading to 0.3](../usage/upgrading-to-0.3.md); the full record is the
[0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md).

## Status at a glance

Each name links to its details further down.

### Sign-in, workspaces and the gateway

| Component | What it is | Status | Where |
|-----------|------------|--------|-------|
| [Workbench and workspace gateway](#workbench-and-workspace-gateway) | The web app people sign in to, and the proxy that opens RAGFlow's pages for one workspace at a time. | Working | `agents_memory/memory/web/`, `agents_memory/platform/gateway/` |
| [Sign-in and the API front door](#sign-in-and-the-api-front-door) | Checks the access key or session token on every request and serves the agents-memory HTTP API. | Working | `agents_memory/platform/` |
| [Native accounts](#native-accounts) | Email-and-password accounts, sessions, and invite and reset links. | Working | `agents_memory/memory/accounts.py` |
| [Mail and one-time links](#mail-and-one-time-links) | Sends invite, reset and sign-in links by email, or prints them when mail is off. | Working; live mail not yet verified | `agents_memory/memory/mail.py`, `agents_memory/memory/auth_links.py` |
| [Account provisioning](#account-provisioning) | How accounts come to exist: an operator or an invite creates them. | Working | `agents_memory/memory/accounts.py`, `agents_memory/memory/cli/admin_users.py` |

### Memory service

| Component | What it is | Status | Where |
|-----------|------------|--------|-------|
| [MCP server](#mcp-server) | The 26 memory, document, annotation, workspace and prompt tools that AI assistants call. | Working | `agents_memory/memory/server.py` |
| [Event store](#event-store) | The Postgres store: the memory tables plus an append-only audit log of events. | Working | `agents_memory/memory/repo.py` |
| [Recall summaries](#recall-summaries) | Turns an investigation into a short summary: what matters now, what was decided, what is open, and why. | Working | `agents_memory/memory/recall.py` |
| [Access keys](#access-keys) | The `sk_am_` keys that agents and scripts use, stored as hashes, with a shape (first characters and last four) that cannot rebuild them. | Working | `agents_memory/auth/apikey.py`, `agents_memory/memory/keymint.py` |
| [Command-line tool (`am`)](#command-line-tool-am) | The `am <noun> <verb>` CLI, generated from the same verb list as MCP. | Working | `agents_memory/memory/cli/` |
| [Memory Skill](#memory-skill) | The Claude Code Skill that calls the MCP server. | Working | `agents_memory/claude-code-skills/agents-memory/` |
| [Team shared memory](#team-shared-memory) | Teams, memberships, team keys and memory that every member can read. | Working | `agents_memory/memory/teams.py`, `agents_memory/memory/scopes.py` |
| [Membership audit log](#membership-audit-log) | A record of every membership change, written by a database trigger. | Working | `agents_memory/memory/migrations/0006_membership_events.sql` |
| [Team API and invites](#team-api-and-invites) | HTTP routes to create teams, invite people, change roles, and leave, transfer or delete a team. | Working | `agents_memory/platform/app_routes_teams.py`, `agents_memory/platform/app_routes_invites.py` |
| [Several keys in one stdio server](#several-keys-in-one-stdio-server) | An optional keyring so one local MCP server can act with one of several named keys. | Working | `agents_memory/memory/keyring.py` |
| [Retention policies](#retention-policies) | Per-team rules that delete old memories and documents. | Working | `agents_memory/memory/retention.py` |
| [Row-level security](#row-level-security) | Postgres policies that stop one workspace from reading another's rows. | Working | `agents_memory/memory/rls.py` |
| [RAGFlow tenant per workspace](#ragflow-tenant-per-workspace) | Gives each workspace its own RAGFlow tenant and API token. | Working | `agents_memory/memory/ragflow_tenants.py`, `agents_memory/platform/gateway/tenant_tokens.py` |
| [Several datasets per workspace](#several-datasets-per-workspace) | A default document dataset plus up to 19 named ones per workspace. | Working | `agents_memory/memory/workspace_datasets.py` |

### RAGFlow (vendored)

| Component | What it is | Status | Where |
|-----------|------------|--------|-------|
| [RAGFlow engine](#ragflow-engine) | The `/v1` API, document parsing (deepdoc), RAGFlow's agent engine and its `rag/` module. | Vendored, working | `ragflow/` |
| [RAGFlow MCP server](#ragflow-mcp-server) | Upstream's MCP server with 3 tools. For operators only. | Vendored, working | `ragflow/mcp/server/server.py` |
| [RAGFlow Memory feature](#ragflow-memory-feature) | RAGFlow's own memories and messages, separate from agents-memory's memory. | Vendored, working | `ragflow/api/apps/restful_apis/memory_api.py` |
| [RAGFlow tables in Postgres](#ragflow-tables-in-postgres) | RAGFlow's relational tables in a `ragflow` schema of an external Pigsty Postgres. | Working | external Pigsty Postgres |
| RAGFlow Vue frontend | A planned Vue rewrite of RAGFlow's web app (`knowledge/frontend-vue`). `LEGACY_NEXT.md` and `MIGRATION_VUE.md` describe a React-to-Vue migration, but the tree ships the React `web/` app and has no `knowledge/` folder. | Not in this checkout | none |

### Assistant and agent-to-agent (A2A)

| Component | What it is | Status | Where |
|-----------|------------|--------|-------|
| [Assistant, default mode](#assistant-default-mode) | `POST /am/v1/agent/messages`: one fixed step that recalls memory and records the exchange, with no LLM. | Partial | `agents_memory/platform/orchestrator.py` |
| [Assistant, LLM mode](#assistant-llm-mode) | An optional LangGraph mode that also retrieves from the workspace's documents. | Partial | `agents_memory/platform/agent_graph.py` |
| Assistant memory tables | The checkpointer, store and `interaction_events` tables of the original assistant design. Only the Postgres host for them exists; their schema belongs to the assistant core, which is not in this repository. | Not in this checkout | none |
| [A2A protocol](#a2a-protocol-and-test-fleet) | A private 0.1 agent-to-agent dialect (not A2A 1.0): wire format, auth and dispatch. The real implementation is the demo agent. Frozen; not the product's A2A layer. | Working (frozen) | `agents_memory/testing/demo_agent/main.py` |
| [A2A relay](#a2a-protocol-and-test-fleet) | `/am/v1/a2a/peers*`: lets a signed-in user call an allowlisted peer of the private dialect. Frozen. | Working (frozen) | `agents_memory/platform/a2a_web.py` |
| [A2A demo-skill contract](#a2a-protocol-and-test-fleet) | The list of skills the demo agent advertises. Used only by tests. | Working (frozen) | `agents_memory/testing/a2a_skills_contract.py` |
| [A2A test fleet](#a2a-protocol-and-test-fleet) | Three demo agents plus infrastructure in Docker Compose. | Working (frozen) | `deploy/docker-compose.test.yml`, `tests/test_real_a2a.py` |

### Deployment, tooling and tests

| Component | What it is | Status | Where |
|-----------|------------|--------|-------|
| [Platform deployment](#platform-deployment) | The Docker Compose stack and `platform_deploy.py` script that run agents-memory's own services. RAGFlow is deployed separately. | Partial | `deploy/docker-compose.platform.yml`, `deploy/Dockerfile.platform`, `scripts/platform_deploy.py` |
| [Hardening and errors](#hardening-and-errors) | Rate limiting, tracing and the one error format shared by every entry point. | Working | `agents_memory/platform/`, `agents_memory/memory/error_catalog.py` |
| [Packaging and tooling](#packaging-and-tooling) | `pyproject.toml`, the lint and test settings, and the local release gate. | Working | `pyproject.toml`, `scripts/gate_local.sh` |
| [Memory gates](#memory-gates) | Isolation and safety checks against a throwaway Postgres. | Working | `scripts/ci/run_memory_gates.sh` |
| [Acceptance suite](#acceptance-suite) | The live end-to-end test that every release must pass. | Working | `scripts/acceptance/`, `tests/acceptance/` |
| [Demo seed and media](#demo-seed-and-media) | A script that seeds demo data, and the recorded walkthrough videos. The old recorder scripts are retired. | Working | `scripts/seed_demo_data.py` |

## Component details

### Workbench and workspace gateway

The *Workbench* is the agents-memory web app. Its task screens are Sign in, Workspaces, a
workspace home with the tabs Members, Memory, Documents and Access keys, Annotations and
Access keys. It has no tool console and no agent, A2A or prompt screens. Its branding says
Workspace / 空间. It uses the shared red brutalist design of both products: `web/tokens.css`
is a byte copy of the debate design's tokens, gated by `scripts/design/contrast_check.py` and
`tests/test_workbench_tokens.py`; light, dark and system themes; a one-row app bar with an
account menu and, on a phone, a bottom bar and stacked table rows.

- **Choosing a workspace.** The chooser lists the personal and team workspaces you can open;
  a card opens the workspace home, whose Documents tab opens a dataset in RAGFlow's own pages
  and whose Members tab lists the members. Owners can add members and remove them; the
  platform's owner and member checks enforce this.
- **The allowlist.** The gateway forwards only the RAGFlow routes listed in
  `gateway/policy.py`, each scoped to the selected workspace or to the caller's account. Every
  other RAGFlow route gets 403 `ROUTE_NOT_ALLOWED`. Calls without a selected workspace are
  rejected, and dataset list and filter responses cannot reveal unrelated datasets. Dataset,
  document and chunk routes and document ingest are all scoped to the workspace.
- **Live membership.** Membership is checked on every request, so the first request after a
  member is removed is denied, even with warm caches. A response stream that opened before the
  removal runs until it ends. Signing out of RAGFlow through the gateway revokes the `ams_`
  session token even after the member was removed.
- **Private chats and Search.** Chats are marked with the account that made them and checked
  against the workspaces that account can open. Saved Search apps are marked the same way and
  limited to the selected dataset and its documents.
- **What members see in RAGFlow.** Agents, Memories and Files are shared by everyone in the
  workspace. An agent built by a removed member keeps running until an owner deletes it. The
  API-token and "Embed into site" dialogs, provider settings, connectors and MCP servers stay
  closed. The navbar shows a workspace chip after Home ("Team · <name>" or "Personal
  workspace"); its menu switches workspace and links to the Workbench Annotations, Memory and
  Workspaces screens. The `?` button opens the bilingual guide, and the avatar name reads
  `<account> · <workspace>`. The Workbench language is applied to RAGFlow's `lng` locale before
  RAGFlow starts, and language changes sync both ways.
- **Annotations in the viewer.** Annotations appear inside RAGFlow's PDF, text and Markdown
  viewers: select text, choose Annotate, and the panel lists, creates and deletes notes through
  the gateway's `/am/v1/tools/*` identity injection. The panel appears wherever the shared
  viewers are used: the standalone viewer, the dataset chunk page, the dataflow result page and
  the Search result preview. See
  [Annotating in the document viewer](../usage/workspaces-and-annotations.md#annotating-in-the-document-viewer).
- **Errors.** Gateway errors keep RAGFlow's `{code, message, data}` shape and add the catalog
  `error` object, in the language of the `am_ui_language` cookie.
- **Sessions.** Browser sessions are stored in Postgres (`agents_memory.gateway_sessions`,
  migration 0015). The row key is the SHA-256 of the cookie, and the credential is sealed with
  AES-GCM under a key derived from the cookie. Sessions survive restarts and work with any
  number of workers. They last 8 hours, at most 5 per account, and expired ones are swept every
  5 minutes. Without `AGENTS_MEMORY_DSN`, every session route answers 503 `STORE_UNAVAILABLE`.
- **Opening a session.** `PUT /workbench/session` opens a session from a personal key or an
  `ams_` session token and never creates a key. Pinned (single-workspace) keys get 403, and
  `POST` answers 404 since 0.3.0. If the platform answers 401 to any call made with the session
  credential, the row is deleted (`NO_SESSION`). `DELETE` also revokes an `ams_` token. The
  credential is lent only to allowlisted `/am/v1` paths that carry `X-AM-Workbench: 1`.
- **Keys and traffic.** The gateway never shows a RAGFlow key to the browser, and it holds no
  `RAGFLOW_API_KEY` (see [RAGFlow tenant per workspace](#ragflow-tenant-per-workspace)). It
  writes one credential-free decision line per request, forwards the browser address as
  `X-Forwarded-For` (trusted only from `AGENT_TRUSTED_PROXIES`), and uses separate client pools
  for short and streaming calls. Behind a TLS proxy it reads the browser address from
  `X-Forwarded-For` only when the proxy is listed in `AM_GATEWAY_TRUSTED_PROXIES`. The
  platform limits each caller (credential, else address) to `RATE_LIMIT_IP_PER_MINUTE`;
  `/health` and `/ready` are never limited, and the shared bucket is off unless
  `RATE_LIMIT_PER_SECOND` is above 0.

Route-by-route behavior: [`ragflow-workspace-route-audit.md`](ragflow-workspace-route-audit.md).

### Sign-in and the API front door

Every credential is checked in Postgres; there is no external identity provider, JWT or
`/refresh` route any more. Code: `agents_memory/platform/{auth/live_principal.py,app_routes_auth.py,app.py,__main__.py}`.

- `Bearer sk_am_…` is looked up by hash in `api_keys`; team keys also get a live membership
  check.
- `Bearer ams_…` is a native session (migration 0014), checked in Postgres on every request.
- Any other bearer token gets 401 `UNAUTHORIZED` without a network call.
- Team keys are accepted on `/am/v1/agent/messages`, `/am/v1/a2a/*` and `/am/v1/tools` (prompt
  templates are tools there). Management routes return 403 for team keys.
- `GET /am/v1/me` reports `auth_method` as `session` or `key`, and the saved `language`.
  `PATCH /am/v1/me` with `{"language": "en"|"zh"}` saves it (`am me language set en|zh`); the
  Workbench saves it from its language switch. It is not an MCP tool (account settings stay off
  the agent surface).
- `python -m agents_memory.platform` serves the API on `:8009`.

The assistant behind `/am/v1/agent/messages` is still partial; see
[Assistant, default mode](#assistant-default-mode) and
[`orchestrator.md`](orchestrator.md#the-front-door-what-runs-today).

### Native accounts

Code: `agents_memory/memory/accounts.py`, `agents_memory/memory/migrations/0014_native_accounts.sql`,
`agents_memory/memory/cli/admin_users.py`, `agents_memory/platform/app_routes_auth.py`.

- Accounts live in `agents_memory.accounts`. Passwords are hashed with the standard library's
  scrypt (N=2^15, r=8, p=3) and a salt per password.
- `POST /am/v1/auth/session` signs in and opens an 8-hour `ams_` session. Only its SHA-256 is
  stored, in `agents_memory.auth_tokens`, and it is checked in Postgres on every request
  (`auth/live_principal.py`). A revoked session or a disabled account gets 401 at once.
- One-time invite and reset links carry an `amt_` token (stored hashed) and are redeemed at
  `POST /am/v1/auth/password`.
- An unknown email, a pending account and a wrong password all get the same 401. Ten failures
  for one email within 15 minutes give 429. This counter lives in the process
  (`auth/throttle.py`), so it assumes one worker.
- There is no public sign-up: see [Account provisioning](#account-provisioning).
- Members and key holders from before migration 0014 became pending accounts.
  `teams.add_member` needs an active or pending account.

Operator guide: [Accounts](../usage/accounts.md).

### Mail and one-time links

Code: `agents_memory/memory/mail.py`, `agents_memory/memory/mail_templates/`,
`agents_memory/memory/auth_links.py`, `agents_memory/memory/cli/admin_users.py`.

- `MAIL_BACKEND` is `resend` (HTTPS API), `smtp` (STARTTLS only; no implicit TLS on port 465)
  or `none`. The default is `none`: nothing is sent, the request reports
  `MAIL_NOT_CONFIGURED`, and the operator prints a link instead with
  `am --profile local accounts link <email> --purpose invite` (or `reset`, `magic`).
- Messages use plain-text English and Chinese templates with fixed subjects. Every message uses
  the reader's saved language first (`accounts.language`, migration 0023). Without one, a sign-in
  or reset link the reader asked for follows the request language; an invite, a request with no
  language, and any link an operator sends without `--lang` hold both languages, English first.
- Invite links last 14 days, reset links 60 minutes and magic sign-in links 15 minutes. The
  `amt_` token sits in the URL fragment `#/auth/<purpose>?token=`. Only its SHA-256 is stored,
  a new token cancels older open ones of the same purpose, and redeeming is one atomic UPDATE.
- Mail requests are rate-limited in Postgres (`agents_memory.auth_mail_log`): 5 per address and
  20 per IP address per hour. Unknown addresses count the same way, so a 429 does not reveal
  which accounts exist.
- Links go only to active accounts. For invites, pending accounts get a set-password link and
  active ones get the workspaces page.
- The HTTP routes that send mail are `POST /am/v1/auth/magic-link`,
  `POST /am/v1/auth/password-reset` and team invites.
- When this was written (2026-11-20), the `resend` and `smtp` backends had not been checked
  against a live mail service.

Setup guide: [Resend key](../usage/keys/resend/README.md).

### Account provisioning

An operator creates accounts (`am admin users create`) or a person accepts an invite. There is
no public sign-up and no external identity provider. Operators also have
`am admin users disable` and `am admin users reset-password`, which work over the host's
database connection. Anyone who presents a valid key or native session is already provisioned.
The old module that created a RAGFlow tenant from a login `sub`, and the external login script,
were deleted on 2026-11-20.

### MCP server

The MCP server is how AI assistants use agents-memory. It is built in
`agents_memory/memory/server.py` (`build_server`), with authentication in `server_auth.py` and the
tools in five `server_tools_<family>.py` files.

- **Tools.** 26 tools cover memory, investigations, sources, documents, annotations, workspace
  discovery and prompt templates. Their names and order come from `TOOL_ORDER` in
  `agents_memory/memory/verbs.py` and are pinned by `agents_memory/memory/test_server_index_stats.py`.
  No tool takes a credential argument; keys come from the server's environment. The 12 tool
  names retired in 0.3.0 are unknown tools (list:
  [Removed aliases](../usage/upgrading-to-0.3.md#removed-aliases)). Index statistics moved to
  `am admin index-stats`.
- **Transports.** Over stdio for local use: `am mcp serve` (`python -m agents_memory.memory mcp serve`).
  Over streamable HTTP for teams at `/am/v1/mcp/` (`agents_memory/platform/mcp_http.py`): bearer
  token only, and each tool call runs as the caller.
- **Documents.** `upload_document`, `parse_document`, `list_documents` and `search_documents`
  work on the caller's workspace. The dataset is chosen on the server (`ensure_dataset`), and a
  foreign dataset id looks like NOT_FOUND. `RAGFLOW_CORPUS_DATASET_ID` is no longer read. When
  RAGFlow is not configured, `search_documents` returns empty results with a
  `RAGFLOW_UNCONFIGURED` warning rather than fake results. `search_documents` hits include
  `document_id` and `dataset_id`. Six tools
  take an optional `dataset_id`; see [Several datasets per workspace](#several-datasets-per-workspace).
- **Memory.** `forget` takes only `memory_id` (any namespace or thread) and also removes the
  memory from the search index, reporting `index_purged` or `index_warning`. `search_memory`
  hits carry a `metadata` block (`namespace`, `thread_id`, `event_id`, or `{}`); when
  `namespace` is `investigation`, `metadata.thread_id` is the investigation id.
  `recall_memory` can opt in to `cross_scope`, which never crosses the `tenant,user` boundary
  (under a team key the boundary is the team). The recall and list tools accept `since` and
  `until` windows.
- **Investigations.** `recall_investigation` takes a `budget_chars` limit (default 6000) and
  reports a `budget` block. A `still_open` line is its summary alone: with `with_items=true`
  each gap comes back as a code (`no_provenance` or `weak_evidence`) beside its summary, for
  a client that words it in its reader's language. `list_investigations` defaults to
  `namespace="investigation"`, and that namespace is reserved for the investigation tools.
  `get_provenance` matches by `claim_id` or by normalized claim text and lists `NEAR_MATCHES`
  when nothing matches exactly. `redact_quote` removes quoted text from a recorded source.
- **Annotations.** Annotations are read and deleted from Postgres only (no RAGFlow call, so no
  warning either). `create_annotation` checks that the document is in the bound dataset and
  writes nothing when RAGFlow is down, answering a `RAGFLOW_UNAVAILABLE` warning. The author or
  a team owner can delete; deletes are
  audited and idempotent (`already_deleted`, `owner_override`).
- **Errors.** Every path returns the closed error envelope; see
  [Hardening and errors](#hardening-and-errors).
- **Tests.** `pytest agents_memory/memory -q -m "not e2e"` (set `AGENTS_MEMORY_TEST_QA_DSN` for the
  database tests). The acceptance suite also starts the real stdio server for each test persona.

More: [`memory-and-persistence.md`](memory-and-persistence.md#the-memory-and-provenance-service),
[Document tools for agents](../usage/corpus-file-ingest.md) and
[`tool-surface-parity.md`](tool-surface-parity.md).

### Event store

Code: `agents_memory/memory/{repo.py,migrations/0001_initial.sql,migrate.py}`. `MemoryRepo` is
assembled from the `repo_*.py` mixins.

- The store keeps investigation events (`investigation_events`) and the tables written with
  them, plus `claim_provenance`, redactable `claim_content` and hashed `api_keys`.
- The append-only event log is an audit trail, written in the same transaction as the tables.
  Its payloads hold structure only, so the tables cannot be rebuilt from it: back up the whole
  `agents_memory` schema, tables and log together.
- Everything lives in the Postgres `agents_memory` schema, never `public`. Two roles split the
  work: `am_migrate` changes the schema (DDL) and `am_app` only reads and writes rows (DML,
  `search_path=agents_memory`). Maintenance jobs use a third role; see
  [Row-level security](#row-level-security).
- Tested against a real database: one tenant or user cannot see another's rows (NOT_FOUND),
  replaying a write is idempotent, and a database outage raises a structured
  `MemoryStoreUnavailable`.

### Recall summaries

Code: `agents_memory/memory/recall.py`.

- `select_salient` picks the important records without an LLM and sorts them into four parts:
  `what_matters_now`, `decided`, `still_open` and `why`, each with real citations.
- An optional LLM can write a narrative on top. It is used only when an LLM key is configured,
  and it may only cite what the deterministic `why` part cites; a narrative with an
  out-of-range citation marker is discarded for the deterministic text.
- Each claim is attached to the single finding that matches it best, so near-duplicate
  findings do not all collect the same citation. The label a citation keeps on its own row
  (`claim_provenance.source_label`, migration 0026) decides first and its text is the
  fallback, so one document cited for two claims gives each claim its own citation.
- Database reads have limits (10 times headroom, with a fixed tiebreak), and the result is
  packed under `budget_chars` with an honest `budget` report (limit, used, dropped, fetch).
- `sources` are upserted by `(source_ref, source_version)` with their `title` and `metadata`
  (the newest citation's: a citation's own label lives on its `claim_provenance` row), and
  `confidence` must be between 0 and 1.

### Access keys

Code: `agents_memory/auth/apikey.py`, `agents_memory/memory/keymint.py`.

- Keys start with `sk_am_`, are stored as SHA-256 hashes, and are compared in constant time
  (`hmac.compare_digest`). `KeyStatus` handles revocation, and a key resolves to a
  `(tenant,user)` `Identity`.
- A key's shape and its last use (migration 0025): a row keeps the key's first characters
  (`key_prefix`, the scheme prefix and four of the secret) and its last four (`key_last4`),
  written by `mint_key` and by `rotate_key` for the new key (`key_shape` never lets the two
  cover half of a key, and the migration's CHECK holds the columns to 10 and 4 characters).
  `KeyResolver.resolve` stamps `last_used_at` when a key is verified: `mark_used` writes at
  most once every five minutes for one key (`KEY_USE_INTERVAL_S`), in the key's own context,
  and a process tries at most that often (`KeyUseThrottle`), so the request path sends no
  write for a key it has just tried. The stamp is advisory: when it cannot be written the
  error's type is logged and the verified key goes on. `list_keys` returns the three: a key
  minted before 0025 never shows a shape, and its `last_used_at` is filled the first time it is
  used.
- `keymint.py` is the only code that inserts into `api_keys` (`mint_key`, `revoke_key`,
  `list_keys`). It records `sub`, `label` and `host` for audit.
- Each person can have at most 10 active keys (`MAX_ACTIVE_KEYS_PER_SUB`). Creating one more
  raises `KeyLimitExceeded`, which the API returns as 409 `KEY_LIMIT_REACHED`. `list_keys`
  returns at most 500 rows.
- `migrations/0003_apikey_identity.sql` adds the `sub`, `label`, `host`, `revoked_at` and
  `tenant_origin` columns, an index on `sub`, and the check
  `sub IS NOT NULL OR tenant_origin='legacy'`.
- Team keys use `tenant_origin='team'` (personal keys use `'provisioned'`). They count against
  the member's own limit and are listed and revoked the same way.

### Command-line tool (`am`)

Code: `agents_memory/memory/cli/`. `tree.py` builds the command tree, `remote.py` is API mode and
`local.py` is local mode. `python -m agents_memory.memory` is the same as `am`.

- **Commands.** There is one command per verb in the registry. Data commands
  (`investigations start|list|recall`, `findings add`, `ruled-out add|list`,
  `provenance add|list|redact`, `memory remember|recall|threads|search|forget`,
  `documents upload|parse|list|search`, `annotations add|list|delete`, `workspaces list`,
  `prompts *`) take the MCP arguments as kebab-case flags, and the global `--workspace` fills
  `workspace_id`. Control commands are `auth`, `keys`, `teams` (with `members`, `invites` and
  `retention`), `datasets`, `admin users`, `admin index-stats`, `accounts link` and
  `mcp serve`. Every documented `am` line is checked by `tests/test_docs_cli_examples.py`.
- **Global flags** work before or after the command: `--profile`, `--workspace`, `--json`,
  `--lang`, `--yes/-y`, `--api-key-stdin`, `--as`, `--verbose`, `--version`.
- **Two modes.** API mode calls `POST /am/v1/tools/{mcp}` and the `/am/v1` REST routes.
  `--profile local --as <user>` runs the same MCP tools in the process as that user (with a
  live membership check for `--workspace`) and the control commands over `AGENTS_MEMORY_DSN`.
- **Profiles and credentials.** `cli/auth.py` reads `[profiles.<name>]` from
  `~/.config/agents_memory/config.toml` (no secrets there) and keys and sessions from
  `credentials.json` (mode 0600). The key is taken from, in order: `--api-key-stdin`,
  `AGENTS_MEMORY_API_KEY`, the keyring alias, the profile key, then the profile session.
  `AGENTS_MEMORY_DEMO_KEY` is no longer read.
- **Sign-in.** `am auth login` signs in through `/am/v1/auth/session`, reuses a saved key that
  still answers `/am/v1/me` or creates one, and prints only the key id. `am keys create` prints a
  plaintext key only to a terminal or with `--json`. `am workspaces use` saves the profile's
  workspace.
- **Safety and output.** Destructive commands ask for confirmation unless you pass `--yes`.
  Output is in English or Chinese (`--lang`). Exit codes come from the error catalog (usage
  errors 2, Ctrl-C 130). Old 0.1 spellings exit 2 since 0.3.0.
- **Tests:** `test_cli.py`, `test_cli_data.py` (local mode, real Postgres), `test_cli_admin.py`
  and `test_cli_login.py` (against the real app), `test_cli_profiles.py`.

Guides: [CLI profiles](../usage/cli-profiles.md). Entry-point comparison:
[`four-surface-parity.md`](four-surface-parity.md).

### Memory Skill

The Claude Code Skill lives in `agents_memory/claude-code-skills/agents-memory/`. Its
`memory_client.py` builds one subcommand per MCP verb in `agents_memory/memory/verbs.py` (the
tool name with dashes) and one flag per schema argument. `test_memory_skill.py` pins the
commands and flags to `VERBS` and `arg_specs`, and the `SKILL.md` command block to
`render_verb_table()`; `tests/test_surface_parity.py` checks them too.

Credentials reach the server only through its environment. Destructive commands need `--yes`;
without it they exit 3 with `CONFIRMATION_REQUIRED`. Old Skill command names exit 2 since 0.3.0.
The live self-test is `scripts/ci/memory_skill_selftest.py` (tested by
`tests/test_memory_skill_selftest.py`). Design: [`memory-skill-design.md`](memory-skill-design.md).

### Team shared memory

Code: `agents_memory/memory/{teams.py,migrations/0005_team_shared_memory.sql,scopes.py,repo.py}`
and `server.py::KeyResolver`. Design: [`team-shared-memory.md`](team-shared-memory.md).

- **Tables.** Migration 0005 adds `teams` and `memberships`. A SQL trigger makes it impossible
  to create or re-scope a team key without a membership.
- **Team keys** (`tenant_origin='team'`) are created with `am --workspace <team_id> keys create`
  or `POST /am/v1/keys` with a `workspace_id`.
- **Membership on every request.** `KeyResolver.resolve` checks membership each time. A removed
  member gets `WORKSPACE_NOT_AVAILABLE` (404).
- **Shared reads.** `Scope.shared`, `scopes.py::scope_for` and a uuid5 event-group id per team
  scope let `_read_filter` return team rows on all 12 read paths.
- **Forget and redact.** Only the author can forget or redact, except for an audited owner
  override (`memory_forgotten_owner_override`, `claim_content_redacted_owner_override`). Both
  also remove the item from the RAGFlow index.
- **Team documents.** Each workspace's dataset is found by the id stored in
  `agents_memory.scope_datasets` (migration 0012), never by its name, so renaming a dataset or
  squatting its name cannot redirect it. The legacy name `agent-memory::<team_id>` is read once
  to fill the table, and a squatted name is never reused. A foreign `dataset_id` gets NOT_FOUND.
  Memory projections sit in a separate hidden dataset per workspace;
  `python -m agents_memory.memory.move_projections` moves older ones.
- **Discovery.** The MCP tool `list_workspaces` lists the workspaces a key can use.
- **Boundaries.** The memory service never accepts `sk_a2a_` test-fleet credentials; this is
  proven at both the MCP and HTTP entry points in `tests/test_a2a_boundary.py`. agents-memory
  does not copy team membership into RAGFlow; the gateway checks membership and uses the
  workspace tenant's token ([Documents in a team](team-shared-memory.md#documents-in-a-team)).
- **Concurrency fix.** `ensure_dataset` in `ragflow_index.py` runs one lookup-or-create at a
  time. A race used to let RAGFlow rename a duplicate to `<name>(1)` and split writes across two
  datasets.

The acceptance suite re-proves team reads, removal and team documents on every release.
History: [team shared memory changelog](../changelogs/2026-09-28-team-shared-memory.md) and
[domain data changes in 0.1.3](../changelogs/2026-11-20-0.1.3-domain-data.md).

### Membership audit log

Code: `agents_memory/memory/migrations/0006_membership_events.sql`, `teams.py`.

- A single AFTER trigger on `memberships` (INSERT, UPDATE OF role, DELETE) is the only writer
  of `membership_events`, so direct SQL cannot skip the audit.
- The module functions record who acted by setting `am.actor_sub` inside the transaction.
  Removal rows keep the old role (`role = old_role`). `change_role` changes a role; on the
  command line use `am teams members role` and `am teams members remove`.

Evidence: [team follow-ups](../changelogs/2026-09-29-team-followups.md).

### Team API and invites

The team routes are under `/am/v1` (migration 0007 adds invites):

| Action | Route |
|--------|-------|
| Create a team | `POST /am/v1/teams` |
| Add a member directly | `POST /am/v1/teams/{team_id}/members` |
| Invite someone | `POST /am/v1/teams/{team_id}/invites` |
| List or revoke invites | `GET /am/v1/invites`, `GET /am/v1/teams/{team_id}/invites`, `DELETE /am/v1/teams/{team_id}/invites/{invite_id}` |
| Accept or decline | `POST /am/v1/invites/{invite_id}/accept`, `POST /am/v1/invites/{invite_id}/decline` |
| Change a role | `PATCH /am/v1/teams/{team_id}/members/{user_id}` |
| Remove a member, or leave | `DELETE /am/v1/teams/{team_id}/members/{user_id}`, `DELETE /am/v1/teams/{team_id}/members/me` |
| Transfer ownership | `POST /am/v1/teams/{team_id}/transfer` |
| Delete (archive) a team | `DELETE /am/v1/teams/{team_id}` |

- Only personal credentials may call these routes (`require_personal_identity`); team keys get
  403. Failures all return the same 404 shape, so they do not reveal which teams exist.
- An invite grants nothing until it is accepted. Only the invitee can accept, with a guard
  against two answers racing. Demoting or removing the last owner returns 409.
- Invites expire after 14 days, revocations record a reason (migration 0013), and answering an
  invite twice is harmless.
- The two invite lists carry the addresses their pages need. The owner's
  `GET /am/v1/teams/{team_id}/invites` gives each invite the invitee's `email`; `GET /am/v1/invites`
  gives each of the caller's own invites the inviter's `invited_by_email`, beside the inviter's
  account id. Both are read from the account row and are `null` when it has none. Whoever may
  read the list may read them (the team's owner; the invitee for their own invites) and nobody
  else: a member gets 403 `OWNER_REQUIRED` and a non-member the closed 404.
- **Deleting a team** (`team_lifecycle.archive_team`, owner only, confirmed by typing the team
  name or id) archives it at once: keys are revoked as `team_deleted`, pending invites are
  revoked, memberships are deleted (audited) and a 1-day retention policy is set. Archived teams
  disappear from every team command and listing. The next `am teams retention run` purges the
  team's rows and deletes its RAGFlow datasets and their bindings; the `investigation_events`
  ledger survives.

Runbook: [Team deletion and purge](../usage/retention.md#team-deletion-and-purge). Evidence:
[team follow-ups](../changelogs/2026-09-29-team-followups.md).

### Several keys in one stdio server

Code: `agents_memory/memory/keyring.py`, `server_auth.py::_guard` (re-exported by `server.py`).

`AGENTS_MEMORY_KEYRING` points at an optional file that maps aliases to keys. `_guard` picks the
key from the environment only: `AGENTS_MEMORY_API_KEY` first, then `AGENTS_MEMORY_KEY_ALIAS`
looked up in the keyring. No tool takes `api_key` or `key_alias`; an unexpected argument is
rejected with `VALIDATION_ERROR`.

This is a convenience for one operator: any local stdio caller can use every alias. It is not a
boundary between tenants.

### Retention policies

Code: `agents_memory/memory/migrations/0008_team_policies.sql`, `retention.py`, `cli/local.py`.
Guide: [Retention](../usage/retention.md).

- **Policy.** `team_policies` holds `tenant` (primary key), `retention_days > 0` and `set_by`.
  Only an owner can set it: `am teams retention set <team> <days>`, with `--document-days` for
  documents. `am teams retention show <team>` shows it. Over HTTP:
  `PUT /am/v1/teams/{team_id}/retention`.
- **Running it.** `am teams retention run <team>` purges (`--dry-run` only counts);
  `POST /am/v1/teams/{team_id}/retention/runs` does the same over HTTP. The library function
  is a dry run by default. `python scripts/platform_deploy.py retention` runs the compose
  `retention` service (profile `ops`) for every team with a policy.
- **Memories.** Expired `memories` rows (by `created_at`) are hard-deleted; this is the store's
  only hard delete (`forget` is a soft delete). Each row is removed from the index first; if
  that fails, the row is skipped and retried next run. Each purge writes a
  `memory_retention_purged` event (idempotency key `retention:<memory_id>`), and each run
  writes a `memory_retention_enforced` summary. The append-only ledger is kept.
- **Documents** are purged only when `document_retention_days` is set, and annotations go with
  their document. The document is deleted in RAGFlow first, then a `corpus_retention_purged`
  event is written (idempotency key `retention:<dataset_id>:<document_id>`). Failures are
  skipped, counted and retried; the summary reports `corpus_purged` and `corpus_failures`. A
  team without a policy causes no RAGFlow calls, and the dataset itself is never deleted.
- **Document age** is RAGFlow's `create_time`, which is in epoch milliseconds and converted to
  seconds. It is the upload time, not the date of the original document. `reference_time` is a
  fixed clock for live tests only; the CLI never exposes it.
- **Tests:** `test_retention_corpus.py` and `tests/extensions/test_ragflow_index_corpus.py`
  (the `list_corpus_documents` and `delete_corpus_document` client functions).

### Row-level security

Code: `agents_memory/memory/rls.py`, `agents_memory/memory/migrations/0018_rls_prepare.sql`,
`0019_rls_enable.sql`. Enforced since 0.3.0.

*Row-level security* is a Postgres feature that filters rows by policy, so a connection can only
see the rows of the workspace it is acting for.

- Policies on every `agents_memory` table outside `rls.RLS_EXEMPT_TABLES` apply to `am_app`.
- Every connection sets a checked, transaction-local context through `rls.connect` /
  `am_set_context`. A refused context results in `NOT_FOUND`.
- Key and membership lookups that run before the tenant is known use definer functions.
- Maintenance jobs run as `am_maint` (`BYPASSRLS`, DML only, no DDL), using
  `AGENTS_MEMORY_MAINT_DSN`; when that is unset they fall back to the owner connection string.
- Memory index projections, the `forget` index purge and HTTP retention's index purge run as the
  acting member (`ragflow_index.acting`), so a team's memory dataset resolves under these
  policies.
- **Kill switch:** run `agents_memory/memory/migrations/rollback/0019_rls_enable.down.sql` by hand.
  `scripts/ci/run_memory_gates.sh` rehearses it, and the acceptance preflight checks the roles
  (`stack.check_rls_roles`).

Threat boundary and policy matrix:
[Isolation enforcement](team-shared-memory.md#isolation-enforcement). Runbook:
[Row-level security](../usage/row-level-security.md). Evidence:
[release record](../changelogs/2026-11-20-rescue-p12.md).

### RAGFlow tenant per workspace

Code: `agents_memory/memory/{ragflow_tenants.py,ragflow_admin.py,token_vault.py,ragflow_index.py}`,
`agents_memory/platform/gateway/tenant_tokens.py`,
`agents_memory/memory/migrations/0016_ragflow_tenants.sql`.

- Every personal and team workspace has its own RAGFlow tenant (`agents_memory.ragflow_tenants`).
  A dedicated RAGFlow admin account, the *provisioner* (`RAGFLOW_PROVISIONER_EMAIL`,
  `RAGFLOW_PROVISIONER_PASSWORD`), creates tenants on the loopback admin server. Each tenant's
  API token is sealed with the `AM_RAGFLOW_TOKEN_KEYS` key ring.
- The platform's document, annotation and assistant-retrieval calls (`RagflowIndex.for_scope`)
  and every gateway forward (`TenantTokens.route_for`) use only that token. Any status other
  than `active`, including a legacy or rolled-back binding, answers 503 `WORKSPACE_PREPARING`.
- The shared tenant is retired. The gateway holds no `RAGFLOW_API_KEY`, and its `/healthz`
  checks `token_keys`. The platform's `/ready` answers 503 without the key ring and salt. The
  service key is still used, but only for the hidden memory datasets.
- Retiring a tenant (`ragflow_tenants_cli retire`) deletes its keys and user, then prints the
  index cleanup for the operator to run (`DELETE $ES_URL/ragflow_<user_id>`).
- `ragflow_tenants_cli status --json` counts only default document bindings as `legacy`. A
  provisioning error, including a model-profile failure, parks the row in `failed` with
  `last_error` set to `<Type>:<reason>`.
- On 2026-11-21 the main QA database migrated 25 legacy workspaces, purged their legacy
  datasets and reached `legacy 0`.

Guide: [RAGFlow tenants](../usage/ragflow-tenants.md). Route audit:
[tenancy decision](ragflow-workspace-route-audit.md#tenancy-decision).

### Several datasets per workspace

Code: `agents_memory/memory/{scope_datasets.py,workspace_datasets.py,ragflow_documents.py}`,
`agents_memory/platform/app_routes_datasets.py`, `agents_memory/platform/gateway/datasets.py`,
`agents_memory/memory/web/screens/datasets.js`. Added in 0.3.0 (migration 0017).

- A workspace has its default documents dataset plus up to 19 named ones (20 in total). One
  more gives 409 `DATASET_LIMIT_REACHED`.
- Named datasets are `scope_datasets` rows `('<ws>::ds::<12 hex>', 'documents')`; their names
  are stored only in Postgres.
- Only owners can create, rename and delete: `/am/v1/workspaces/{id}/datasets`, `am datasets`,
  or the **Documents** tab of a Workbench workspace home.
- Six document and annotation tools take an optional `dataset_id`. Without it, list and search
  (including the assistant's retrieval) cover every dataset the caller can see.
- Inside RAGFlow, the gateway shows the Postgres names and keeps RAGFlow's own create and delete
  at 403.
- Retention and the archived-team purge cover every dataset.

Evidence (run under row-level security on 2026-11-21):
[several datasets per workspace](../changelogs/2026-11-20-release-0.3.0.md#phase-11-several-datasets-per-workspace-arch-09).

### RAGFlow engine

`ragflow/` is upstream RAGFlow v0.27.2 (the `/v1` API, deepdoc parsing, the agent engine and
the `rag/` module with embeddings and `task_executor`). It was re-synced to upstream on
2026-09-26; `ragflow/UPSTREAM.md` records the version and every local change. The 2026-11-17
walkthrough shows workspace retrieval and Agent retrieval working. That does not certify every
parser, embedding provider or deployment combination.

### RAGFlow MCP server

`ragflow/mcp/server/server.py` is upstream's 3-tool server: `ragflow_retrieval`,
`ragflow_list_datasets` and `ragflow_list_chats`, thin HTTP proxies to `/api/v1/*`. It is for
operators only; agents-memory does not call it.

Before the 2026-09-26 sync (commit `7afd3f2`), this file was a locally extended 49-tool server
(25 `ragflow_*` SDK tools and 24 `ragflow_web_*` tools, including PDF annotations). That
version survives only in git history (`git show 6c0ec19:ragflow/mcp/server/server.py`). It was
not restored; instead, its file-upload tools were rebuilt on the agents-memory
[MCP server](#mcp-server). Record:
[lost MCP tools](../issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md).

### RAGFlow Memory feature

RAGFlow v0.27.2 has its own Memory feature (`ragflow/api/apps/restful_apis/memory_api.py`,
`ragflow/api/db/services/memory_service.py`). It has 12 routes (`/memories` create, read,
update, delete and config, and `/messages` create, read, update, delete and search) with
"me" and "team" permissions. Its team model uses `UserTenant` roles owner, admin and normal
(`api/db/db_models.py`), `TenantPermission.ME`/`TEAM` (`api/db/__init__.py`) and a dataset
visibility filter (`knowledgebase_service.py::_visibility_and_status_filter`).

It is separate from agents-memory's memory. agents-memory access keys do not reach it directly.
In RAGFlow's pages, the gateway forwards the `/memories` and `/messages` routes with the
workspace tenant's token (`gateway/policy.py`), so the members of a workspace share its RAGFlow
Memories.

### RAGFlow tables in Postgres

On 2026-06-23, RAGFlow's relational tables were created in the `ragflow` schema of an external
Pigsty Postgres. They were created with the standalone `init_database_tables()`, as the
`ragflow` role, with `DB_TYPE=postgres` and `search_path=ragflow`: 23 tables in `ragflow`, none
in `public` or `agents_memory`. This covers relational metadata only; the vector store, object
store and Redis remain RAGFlow's own infrastructure.

### Assistant, default mode

`POST /am/v1/agent/messages` runs one fixed, LLM-free step (`orchestrator.run_agent_step` in
`agents_memory/platform/orchestrator.py`, routed by `app_routes_agent.py`). The old root `/agent`
route answers 404 since 0.3.0.

1. Recall memories scoped to `(principal_id, thread_id)` through the shared `MemoryRepo` and
   `Scope`.
2. Build the answer from the recalled evidence.
3. Save the exchange with `record_memory` (namespace `agent`, kind `episode`).

It fails closed: no credential gives 401, a missing `thread_id` gives 400 `VALIDATION_ERROR`,
and an unset database connection gives a closed 500. `tests/test_orchestrator_slice_e2e.py`
proves the write and recall against real Postgres; the local gate runs it in its database
steps. It is partial because it only echoes evidence. The default mode has no LLM, and the
optional LLM mode below has not passed acceptance with a real provider.

### Assistant, LLM mode

Set `AGENTS_MEMORY_AGENT_MODE=llm` to use `agents_memory/platform/agent_graph.py`. It recalls
scoped memory, retrieves from the workspace's documents, and can ask for more read-only
`ragflow_retrieval` calls.

- Both kinds of retrieval go through `repo.search_corpus` on the workspace index, routed to the
  workspace's RAGFlow tenant by `for_scope`. The platform no longer calls RAGFlow's MCP server.
- The model supplies only a question. The workspace and result limit are fixed on the server,
  and the model cannot list datasets or chats or change anything.
- If retrieval fails, the answer comes from memory only, with a `RAGFLOW_UNAVAILABLE` warning.
- Offline tests cover the tool loop and citations. The live check is the acceptance suite's
  `assistant` scenario. Durable graph checkpoints and the full designed assistant do not exist
  yet. The default mode is still the fixed step above.

### A2A protocol and test fleet

- **Frozen.** The relay, the demo agent and the fleet speak a private 0.1 dialect and are not
  the product's A2A layer; remote agents join debates through agents_debate's A2A 1.0 seats.
  They get no new features and no new callers; security fixes still land and their tests
  still run. The findings deferred with them, EXCH-11 among them, are in
  [`2026-11-22-frozen-a2a-relay.md`](../issues/2026-11-22-frozen-a2a-relay.md).
- **Protocol.** The real implementation of the private dialect is the demo agent,
  `agents_memory/testing/demo_agent/main.py`. See [`multi-agent-a2a.md`](multi-agent-a2a.md).
- **Demo-skill contract.** `agents_memory/testing/a2a_skills_contract.py` holds only
  `DEMO_A2A_SKILLS` and its getters. It is used by the demo agent and by a drift test. The older
  `SkillRegistry`, `add_skills_endpoint` and six built-in canned skills were deleted on
  2026-10-03 because nothing used them. The same day, the unused outbound `can_call` keys were
  removed from `config/test_agents.yaml`; the access list only controls who may call in.
- **Test fleet.** `deploy/docker-compose.test.yml` builds and runs three agents, and
  `tests/test_real_a2a.py` drives them over HTTP. Agent ports are bound to loopback only
  (`127.0.0.1:8010-8012`), Postgres and Redis are not published to the host, and
  `POSTGRES_PASSWORD` comes from `A2A_FLEET_PG_PASSWORD` (generated by `scripts/gen_secrets.sh`).
  The `image` step of `scripts/gate_local.sh` runs
  `docker compose -f deploy/docker-compose.test.yml build`, so all three images must build.

### Platform deployment

Code: `deploy/docker-compose.platform.yml`, `deploy/Dockerfile.platform`, `scripts/platform_deploy.py`.
Guide: [Deployment](../usage/platform-deployment.md).

Added 2026-10-13. It runs a healthy non-root API and a private Postgres, with separate roles for
schema changes and data access, migrations, a `/ready` check, hashed runtime pins, and an
initialization you can repeat without losing existing secrets. `platform_deploy.py` also has:

- `check` and `check --native`: a preflight for Docker Compose 2.20 or newer, required settings
  and a built UI.
- `create-user`: creates the first owner.
- `ragflow-env`: writes settings for a RAGFlow in Docker bound to loopback.
- `retention`: runs retention for every team with a policy.

It is marked partial because it deploys only agents-memory's own services; RAGFlow is deployed
separately and connected through the workspace gateway.

### Hardening and errors

Code: `agents_memory/platform/` (importable as `agents_memory.platform.*`). See
[`agent-services.md`](agent-services.md).

- `create_app()` calls `_wire_hardening`, which adds tracing and rate limiting
  (`app.state.wired_hardening`), then always registers the error handlers.
- **One error format.** HTTP routes, the gateway, MCP tools and the CLI all return
  `{"error": {code, message, message_zh, request_id, details}}` from one catalog,
  `agents_memory/memory/error_catalog.py`, which holds the English and Chinese text, the HTTP
  status and the CLI exit code. `Accept-Language` or `am_ui_language` choose the `message`
  language. Request validation errors are 400 `VALIDATION_ERROR` and name only the fields,
  including a request body the parser cannot take. A
  removed member or a foreign workspace gets `WORKSPACE_NOT_AVAILABLE` (404).
- **Circuit breaker.** It is scoped per route template (a raw path only when no route matches;
  see [agent services](agent-services.md)), with `/health` and `/_internal/*` exempt.
  Its state history and the per-IP limiter table are bounded, and state changes are logged.
- **Tracing.** Spans are written as structured INFO logs by design; exporting them to
  OpenTelemetry needs an owner decision.
- The helper modules are split under 500 lines (`rate_limit_buckets.py`, `circuit_breaker.py`,
  `tracing_models.py`, re-exported). The unused cache module and decorators were deleted on
  2026-11-20.

### Packaging and tooling

Code: `pyproject.toml`, `setup.py`, `scripts/gate_local.sh`. Details:
[Tooling and runtimes](repository-layout.md#tooling-and-runtimes).

- `pyproject.toml` describes `agents-memory` 0.3.0 (`requires-python>=3.13`), finds packages
  with `include = ["agents_memory*"]`, and holds `[tool.ruff]` and `[tool.pytest.ini_options]`.
  `pip install -e ".[dev]"` sets up development. `ragflow/` is excluded from ruff and pytest.
- **Lint.** Ruff is pinned exactly (`ruff==0.16.9`). `[tool.ruff.lint] select` lists the
  413 default rules of 0.16.9, so an upgrade cannot quietly change the gate, plus `E501`.
  `ruff format` wraps code at 100 columns and the gate checks it (`ruff format --check`);
  `E501` caps what the formatter cannot wrap at 120, so the 500-line file rule is not met
  with long lines. Only `BLE001` is ignored, and bugbear's `extend-immutable-calls` allows FastAPI's `Depends`, `Query` and
  `Path`.
- **Tests.** `filterwarnings` hides four known third-party deprecation warnings, so new ones
  show up. `setup.py` keeps `test_*` and `conftest` modules out of the built wheel, which
  `pyproject.toml` settings alone cannot do.
- **Dependencies.** Every core dependency has a lower bound and a next-major upper bound.
  `uv.lock` is the one lock; `deploy/requirements.platform.lock` (the image's hashed pins) is
  exported from it, and the gate's `lock` step fails when the two differ.
- **Coverage.** Coverage leaves out `*/test_*.py` and `*/conftest.py`, so it measures product
  code. The gate's `unit` step needs at least `COV_FLOOR` (56) without a database, and its
  `coverage` step needs at least `COV_COMBINED_FLOOR` (87, from a measured 89.98%) for unit and
  database steps together.
- **No hosted CI.** `.github/workflows/` was removed in 0.1.2. `bash scripts/gate_local.sh` is
  the gate; see [local gate](testing-and-development.md#local-gate).

### Memory gates

`scripts/ci/run_memory_gates.sh` is the `memory-gates` step of `scripts/gate_local.sh`. It starts
a throwaway Postgres, creates the roles, and runs the isolation, idempotency and
database-outage gates, plus the row-level security rollback rehearsal.

The gate's `secrets` step runs `scripts/security/scan_secrets.py --tracked --fail-on-defaults`.
RAGFlow's vendored `conf/service_conf.yaml` contains upstream's default passwords; the scanner
treats known vendored defaults as a separate scope, while checks for live secrets stay global.
To scan git history, run `scan_secrets.py --refs HEAD` by hand
([history secrets issue](../issues/2026-09-04-git-history-secrets.md)).

### Acceptance suite

Code: `scripts/acceptance/` (`run.sh`, `main.py`, `kit.py`, `scenarios/`), tests in
`tests/acceptance/`. Guide: [Acceptance](../usage/acceptance.md).

- One entry point creates four throwaway test users (`owner`, `member`, `removed`,
  `outsider`) and drives them through `/am/v1`, remote MCP, stdio MCP, the CLI, the Skill and
  the gateway.
- It has ten scenarios: `personas`, `repros`, `documents`, `investigations`, `assistant`,
  `a2a`, `retention`, `login`, `tenancy` and `datasets`.
- `--dry-run` prints the plan and `--preflight` runs read-only checks. There is a hard cap on
  model calls and a soft cap on tokens.
- Everything it creates is written to a registry first and cleaned up afterwards (nothing
  left behind), and redacted evidence is saved privately under `.acceptance/<run id>/`.
- Every release tag needs two passes in a row with `--fleet up --require all`.
- It replaced the separate live gates of 2026-09 (the team gates, the real-user gate, the
  document retention gate and the stdio smoke test).

Evidence: [live acceptance for 0.2.2](../changelogs/2026-11-20-live-acceptance-0.2.2.md).

### Demo seed and media

- `scripts/seed_demo_data.py` uses plain httpx against the RAGFlow v0.27.2 REST API. It reads
  credentials only from the environment, uses a dataset with a unique name, keeps its data with
  `--keep`, and prints `SEED_OK` or `SEED_FAIL`. On 2026-09-29 it ran green: 3 documents
  parsed, an assistant answered, and everything was deleted afterwards.
- The old browser-recorder scripts (`capture_screenshots.py`, `record_hybrid.py`,
  `record_demo_video.py`, `record_one_take.sh`, `burn_cursor.py`, `ragflow_page_api.py`) stay
  retired, because the Vue-era pages they recorded no longer exist.
- The current English and Chinese walkthrough videos were recorded by hand. They are GitHub
  Release assets (`demo-2026-11-17`), indexed in
  [`docs/assets/demo-video/README.md`](../assets/demo-video/README.md) and described in the
  [demo runbook](../usage/demo-media-runbook.md).

Record: [stale demo scripts](../issues/2026-09-27-stale-demo-scripts.md) (resolved in the
[2026-09-29 sweep](../changelogs/2026-09-29-issue-register-sweep.md)).

## Things that catch people out

Some older docs disagree with the code. These are the known cases.

1. **Machine-specific paths in old plans.** `scripts/start_all.sh` and `scripts/stop_all.sh`
   find the repo with `git rev-parse --show-toplevel` and accept the `RAGFLOW_DIR`, `PY`
   (default `.venv/bin/python`) and `AGENT_PID_FILE` overrides, so they run anywhere. Plan docs under `docs/plans/` from before 2026-08 still use another developer's
   paths and `$CONDA_PREFIX`; adapt them before you run anything from them.
2. **Port 8008 versus 8009.** The API runs on **8009**: `start_all.sh` exports
   `AGENT_PORT=8009`, matching `__main__.py`. Old plan docs (`REAL_TESTING_SUMMARY.md`,
   `RAGFLOW_AGENT_TEST_GUIDE.md`, `REAL_TESTING_GUIDE.md` and the 2026-06-17 plans) still say
   8008. `docs/plans/QUICK_START.md` is a 13-line superseded stub that points to the root
   README.
3. **`start_all.sh` starts only the API.** It checks whether the RAGFlow backend answers on
   `http://127.0.0.1:9380/v1/system/version`. If not, it warns that retrieval is unavailable
   and starts the API anyway, because the memory step works without RAGFlow. It then launches
   the API on :8009, waits for `/health` to answer `{"status": "ok"}`, and writes a pidfile for
   `stop_all.sh`. The assistant behind it is still partial; see
   [Assistant, default mode](#assistant-default-mode).
4. **Conflicting "done" claims in old roadmaps.** The optimization proposal's appendix says
   assistant phases 1 to 3 pass all tests (in the author's environment), while `todo.md` shows
   the integration blocked at phase 1 and the assistant not started. Neither is current; use
   this page.
5. **Stale RAGFlow paths and tool counts.** The 2026-09-26 sync (commit `7afd3f2`) replaced the
   49-tool MCP server with upstream's 3-tool server, deleted `ragflow/mcp_test/` and
   `ragflow/api/frontend.py`, and moved the REST code from `api/apps/sdk/*` to
   `api/apps/restful_apis/*`. Anything that cites the old paths or the 49-tool count is out of
   date.
6. **Embedding failures in a new RAGFlow tenant.** In RAGFlow v0.27.2,
   `user_default_llm.default_models` no longer sets a tenant's default models. A tenant with no
   embedding model fails in `task_executor` with `Fail to bind embedding model`
   (`get_tenant_default_model_by_type` raises). The fix is to register the provider and default
   model through RAGFlow's REST API. On 2026-09-27 this was done for DashScope
   (`qwen3.7-text-embedding@dashscope@Tongyi-Qianwen`), and two related bugs in
   `agents_memory/memory/ragflow_index.py` were fixed. Today tenant provisioning sets the model
   profile, and a failure parks the tenant in `failed`
   ([RAGFlow tenant per workspace](#ragflow-tenant-per-workspace)). Record:
   [embedding blocker fix](../changelogs/2026-09-27-embedding-blocker-fix.md).

## What this means for an agent working here

- The run scripts are portable and the API listens on **8009**. If a plan or design doc tells
  you to use another developer's paths or port 8008, adapt it and note the correction.
- `ragflow/langchain_agent/` and a Vue frontend are not in this repository. Decide whether your
  task needs them written or vendored first.
- When you build something marked **Not in this checkout**, change its status on this page in
  the same change.

## Release history

Dated status notes, newest first. Each links to its full record.

- **2026-11-21, release 0.3.0.** Full `scripts/gate_local.sh` pass and two consecutive 10 of 10
  acceptance passes with nothing left behind on `89b3d9b`; local tag `v0.3.0`. All 0.2 aliases
  removed. [0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md).
- **2026-11-20, member mode reopened (0.3.0).** Each workspace has its own RAGFlow tenant, so the
  RAGFlow navbar and home page show Agents, Memories and Files to members again. The API-token
  and "Embed into site" dialogs, provider settings, connectors and MCP servers stay closed, and
  the Workbench team screen and the guide say so in English and Chinese.
  [0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md).
- **2026-11-20, structure and docs (0.2.1).** Every product file is 500 lines or fewer, enforced
  by `tests/test_repository_layout.py` (three CI harnesses are listed exceptions). The empty
  `extensions/a2a/` placeholder was removed, and [`tool-surface-parity.md`](tool-surface-parity.md)
  is generated from the verb registry. [Record](../changelogs/2026-11-20-rescue-p7.md).
- **2026-11-20, operations (0.2.0).** `platform_deploy.py` gained the preflight, `create-user`,
  `ragflow-env` and `retention`. The memory tools are served over authenticated streamable HTTP
  at `/am/v1/mcp/` (26 tools). The gateway gained decision logging, `X-Forwarded-For` handling
  and separate client pools. RAGFlow creates its RSA key on start, `ragflow/UPSTREAM.md` lists
  every vendored change, and demo media became release assets. Exit checks 1 to 9 passed on a
  compose stack from a fresh clone. [Record](../changelogs/2026-11-20-rescue-p6.md).
- **2026-11-20, human surfaces (0.2.0-rc2).** Gateway sessions moved to Postgres (migration 0015)
  and survive restarts; a Workbench sign-in never creates a key. The Workbench became six
  bilingual task screens with a shared light and dark theme. The browser suite passed 16 of 16
  in English and Chinese, light and dark. [Record](../changelogs/2026-11-20-rescue-p5.md).
- **2026-11-20, interface v1 (0.2.0-rc1).** One verb registry (`agents_memory/memory/verbs.py`) and
  one bilingual error catalog drive MCP, HTTP, the CLI and the Skill. MCP went from 29 to 26
  tools; HTTP moved to `/am/v1/...`; the CLI became a noun-verb tree with profiles; the Skill
  moved to `agents_memory/claude-code-skills/agents-memory/`. The old names stayed as aliases until
  0.3.0. [Record](../changelogs/2026-11-20-rescue-p4.md).
- **2026-11-19, gateway allowlist.** A review reproduced a leak of the service token and a
  removed member downloading team files through the gateway, which until then forwarded every
  native RAGFlow call with the service identity. Since then the gateway forwards only the
  allowlist in `gateway/policy.py` and returns 403 for everything else, and checks membership
  live on every request.
- **2026-11-17, walkthrough.** Reviewed Chinese and English recordings show the Workbench-to-RAGFlow
  path: entering personal and team workspaces, owner-managed membership, shared team documents,
  upload and parsing, retrieval, chat with citations, Search, and an Agent retrieval run. Browser
  checks covered workspace entry, member listing, loading personal chats and configuration
  pages, and English locale setup.
- **2026-11-16, workspace entry.** RAGFlow's pages began to use an agents-memory workspace
  session. The chooser showed each joined team, owners could add and remove members, and the
  server-held key was restored after browser navigation. Team dataset files were shared and
  chats filtered to the signed-in account. This deployment used a narrower connector and
  provider policy, later replaced by the allowlist above.
- **2026-11-13, workspaces and annotations.** A personal key could list personal and team
  workspaces and select one for memory, document, prompt and annotation operations, with
  membership checked on each request. Migration 0010 added saved document annotations with
  private or team visibility. MCP had 29 tools at that time. Plan:
  [team datasets, Workbench and annotations](../plans/2026-11-13-team-dataset-workbench-annotations.md).
