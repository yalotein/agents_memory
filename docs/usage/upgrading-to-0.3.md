# Upgrading to 0.3.0 and 0.3.1

> **File locations changed on 2026-11-21.** The Dockerfile and the Docker Compose files moved
> from the repository root into [`deploy/`](../../deploy/README.md), and `secrets.env.example`
> moved into `config/`. If your checkout is newer than that, add `deploy/` to the compose file
> paths in the commands below (for example `deploy/docker-compose.platform.yml`).

This page is for operators who move a running deployment from 0.2.x to 0.3.0. It lists
the steps in order, then explains each change and what it means for your users.

0.3.0 is one upgrade: there is no 0.2.3 and no 0.3.0 release candidate to pass through.
Every section below applies. What shipped is in the
[0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md), and the reasons behind each
change are in the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md#owner-answers-2026-11-19).

Some terms used on this page:

- A *workspace* is where documents and memories live. Each person has a personal workspace,
  and each team has one.
- A *tenant* is a private space inside RAGFlow. From 0.3.0, every workspace gets its own
  tenant, so one workspace can never see another's files.
- The *owner DSN* is the Postgres connection string for the role that owns the
  `agents_memory` schema. Migrations, backups and maintenance jobs use it. The application
  itself connects with a less privileged role, `AGENTS_MEMORY_DSN`.
- *Row-level security* (RLS) is a Postgres feature that hides rows the current role may not
  see. 0.3.0 uses it to keep workspaces apart inside the database.
- The *acceptance suite* is the live end-to-end test run that decides whether a deployment
  works. See [acceptance.md](acceptance.md).

## Deploy order

Before you start, move every client off the 0.2 names (see [Removed aliases](#removed-aliases)).
From 0.3.0 the old names fail instead of warning.

1. **Back up and check.** Run
   `pg_dump -n agents_memory "<owner dsn>" > agents_memory.sql`, take a RAGFlow snapshot in
   the same window, and store `AM_RAGFLOW_TENANT_SALT` with the backup. Run the pre-flight
   queries in [Datasets](#datasets) and
   [Row-level security kill switch](#row-level-security-kill-switch); both must print `0`.
   Set the tenancy settings from [Tenants and migration](#tenants-and-migration).
2. **Migrate and start.** If you use custom unit files, update them first
   ([Module path](#module-path)). Then run `python scripts/platform_deploy.py up`. It
   applies the migrations through `0019_rls_enable` and starts the stack.
3. **Move every workspace to its own tenant.** Follow the
   [tenant migration steps](#tenants-and-migration). Then run
   `python -m extensions.memory.ragflow_tenants_cli status --json`. It must report `legacy 0`
   and `failed 0` before members use 0.3.0.
4. **Run the acceptance suite twice in a row.** Run
   `bash scripts/acceptance/run.sh --fleet up --require all`. Both runs must show every
   scenario as PASS and `residue=0`. On a slow model provider, see
   [provider latency](acceptance.md#provider-latency).
5. **Only after that, delete the old shared data:**
   `ragflow_tenants_cli purge-legacy --all --apply`.

## From 0.3.0 to 0.3.1

0.3.1 adds no database migration. It adds a separate database role for maintenance jobs,
called `am_maint`. Maintenance jobs, such as retention and the tenant check, work across
all workspaces, so they need a role that row-level security does not restrict. The role
cannot change the schema.

On a Docker Compose deployment:

1. Run `python scripts/platform_deploy.py init`. It adds `AM_MAINT_PASSWORD` to
   `secrets.env` and leaves your other values alone.
2. Run `python scripts/platform_deploy.py up`. This creates the `am_maint` role, and the
   `retention` and `ragflow-tenants` services connect as it. See
   [row-level security](row-level-security.md) for how the role fits in.
3. If you set `AM_AGENT_API_KEY` and `OPENROUTER_CHAT_MODEL`, run
   `ragflow_tenants_cli reconcile` once. This gives existing workspaces a chat model in
   RAGFlow. New workspaces get it automatically.

On a server without Compose, run `python -m extensions.memory.provision` with
`AM_MAINT_PASSWORD` set, then set `AGENTS_MEMORY_MAINT_DSN`. Without it, the jobs keep
using the owner connection, as in 0.3.0.

What else behaves differently:

- `am --profile local --as <name> teams retention run` now works for an operator who is
  not a member of the team. It connects with the maintenance role (or the owner
  connection), and `--as` only names who ran it in the audit record.
- If setting up a new workspace's model fails because the provider is briefly slow, it is
  tried once more before the workspace is marked as failed.
- The document migration no longer skips a user's own file just because it is named like
  `<uuid>.txt`. Only files marked as stored memories are left out.

Full record: [release 0.3.1](../changelogs/2026-11-21-release-0.3.1.md).

## Viewer annotations

Members can now annotate documents inside the RAGFlow document viewer. They select text in
the PDF, text or Markdown preview, choose **Annotate**, and browse or delete notes in the
**Annotations** panel. Deletes cannot be undone and are recorded in the audit log.
[Annotating in the document viewer](workspaces-and-annotations.md#annotating-in-the-document-viewer)
explains the rules and the known limits (one PDF page per selection, and the browser
versions that support the CSS Highlight API).

What this means for the upgrade:

- **No migration and no new routes.** The viewer calls the existing
  `POST /am/v1/tools/{list,create,delete}_annotation` routes through the gateway session
  (`X-AM-Workbench: 1`). The identity allowlist already covers them.
- **Rebuild the RAGFlow web bundle.** The panel is part of `ragflow/web`. A deploy that
  serves an old `dist` shows no panel. The Docker web stage
  (`Dockerfile.platform --target web`) builds it.
- **Nothing to configure.** The panel appears only when the served `conf.json` contains
  `workbenchUrl`, which happens in member mode. The gateway adds it at runtime.

## Tenants and migration

Every personal and team workspace now gets its own RAGFlow tenant with a sealed API token.
The gateway forwards each member's request with that workspace's token. The commands and
statuses are in [RAGFlow provisioner](ragflow-tenants.md#ragflow-provisioner),
[RAGFlow tenants](ragflow-tenants.md#ragflow-tenants) and
[Migrating workspaces to their own tenants](ragflow-tenants.md#migrating-workspaces-to-their-own-tenants).

### What to plan for

- **Cost.** Each tenant adds about 4 Elasticsearch shards, so one ES node holds roughly 250
  tenants. Every document is embedded again, once, during the migration. Some data is lost
  (see below).
- **The provisioner.** The RAGFlow admin server listens on `127.0.0.1:9381` only. A
  dedicated *provisioner* account, a RAGFlow superuser that is never the bootstrap admin,
  creates the tenants.
- **Secrets.** `gen_secrets.sh` generates `AM_RAGFLOW_TOKEN_KEYS` (the key ring that seals
  tenant tokens) and `AM_RAGFLOW_TENANT_SALT`. The salt can never be rotated, because tenant
  emails are derived from it.
- **Downtime.** Announce one maintenance window. Each workspace is frozen for writes while
  its own documents move, and tables are locked briefly while the new migrations apply.
- **Agents, Memories and Files return for members.** See
  [What members see](#what-members-see) below.

### Tenant migration steps

1. **Back up.** Run `pg_dump -n agents_memory "<owner dsn>" > agents_memory.sql`, snapshot
   RAGFlow in the same window ([Backup and restore](operations.md#backup-and-restore)), and
   store `AM_RAGFLOW_TENANT_SALT` with the backup. A restore without the salt cannot find
   any tenant again.
2. **Configure.** In `secrets.env`, set the provisioner (`RAGFLOW_PROVISIONER_EMAIL`,
   `RAGFLOW_PROVISIONER_PASSWORD`), the key ring `AM_RAGFLOW_TOKEN_KEYS` and the salt.
   `./scripts/gen_secrets.sh` fills in the generated secrets. Create the provisioner
   superuser and start the admin server on loopback.
3. **Migrate the database.** `python scripts/platform_deploy.py up` applies the new
   migrations (`0016_ragflow_tenants` and the later 0.3.0 migrations) and starts the stack.
4. **Create the tenants.** `python -m extensions.memory.ragflow_tenants_cli reconcile`
   creates a tenant for every workspace.
5. **Dry run.** `python -m extensions.memory.ragflow_tenants_cli migrate --all --json`
   changes nothing and prints per-workspace counts (documents, bytes, chats, searches).
   Publish them before the window.
6. **Migrate, inside the window.** `migrate --all --apply --json`. Writes to a workspace are
   frozen only while its own documents move.
7. **Check.** `ragflow_tenants_cli status --json` must show `legacy` 0 (and `failed` 0,
   `migrating` 0) before you retire the shared tenant.
8. **Deploy 0.3.0 for members** and run the acceptance suite.
9. **Purge, last.** Only after acceptance passes, run
   `ragflow_tenants_cli purge-legacy --all --apply`. A rollback needs the old datasets, so
   never purge earlier.

### What is lost in the migration

- **Manual chunk edits and disabled-chunk flags.** Documents are parsed and embedded again in
  the new tenant. The document-level enabled flag survives; per-chunk changes do not.
- **Chat messages.** RAGFlow cannot recreate them, so each chat's history becomes one
  Markdown file in the owner's personal Files, for current members only. Chats of past
  members stay unattributed and are not exported. A removed member's private chats stay
  invisible.
- **Embed tokens.** Chat and search embedding (beta) tokens stay off.

### Elasticsearch space after retiring a tenant

RAGFlow never drops a deleted tenant's chunk index. After
`ragflow_tenants_cli retire --scope S --delete-user`, run the index-drop line it prints
(`curl -X DELETE "$ES_URL/ragflow_<ragflow user id>"`) against RAGFlow's Elasticsearch to
get the space back.

### What members see

Inside a workspace, the RAGFlow navbar and home page show Agents, Memories and Files again,
limited to that workspace's tenant. All members of a team share its agents, memories and
files. An agent built by a member who later left keeps running until an owner deletes it.

Some things stay hidden or closed: the API-token dialog and the agent page's "Embed into
site" item are hidden, and provider settings, connectors and MCP servers answer HTTP 403.
Rebuild the RAGFlow web bundle (`Dockerfile.platform --target web`) so the navbar change is
served.

### Shared RAGFlow tenant retired

Before 0.3.0, all workspaces shared one RAGFlow tenant, reached with a service key. That
shared tenant is now retired.

- **Migrate first.** Run `python -m extensions.memory.ragflow_tenants_cli status --json` and
  upgrade only when `legacy` is `0`. From 0.3.0, a workspace whose RAGFlow tenant is not
  `active` answers 503 `WORKSPACE_PREPARING` until it is migrated. That covers a legacy
  binding, a migration in progress, or a scope rolled back with
  `ragflow_tenants_cli rollback`. The service key never serves its documents again.
- **The gateway holds no RAGFlow service key.** `docker-compose.platform.yml` no longer
  passes `RAGFLOW_API_KEY` to the gateway, and a native gateway ignores it. Keep
  `RAGFLOW_API_KEY` for the platform, which uses it only for the hidden memory datasets.
- **New required settings.** `python scripts/platform_deploy.py check` now fails when
  `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_EMAIL` or
  `RAGFLOW_PROVISIONER_PASSWORD` is empty.
- **Health checks.** The gateway's `/healthz` reports `token_keys` (instead of
  `ragflow_api_key`) as failed when `AM_RAGFLOW_TOKEN_KEYS` is missing or does not parse.
  The platform's `/ready` answers 503 `RAGFLOW_UNAVAILABLE` (`tenancy_not_configured`)
  without the key ring and salt, unless `RAGFLOW_API_KEY` is empty too (memory-only mode). See [platform deployment](platform-deployment.md).

## Datasets

A *dataset* is a named collection of documents inside a workspace. Each workspace now has
its default dataset plus any named ones its owners create. What users see is in
[Datasets](workspaces-and-annotations.md#datasets).

The rules:

- At most 20 document datasets per workspace, the default included.
- Only owners can create, rename and delete datasets.
- Names are stored only in Postgres. Renaming does not rename anything in RAGFlow.
- There is no per-dataset retention setting. The team's `document_retention_days` and team
  purges cover every dataset.
- `dataset_id` is an optional selector on six document and annotation tools:
  `upload_document`, `parse_document`, `list_documents`, `search_documents`,
  `create_annotation` and `list_annotations`. Without it, list and search cover every
  dataset the caller can see.

### Pre-flight check

Migration `0017_workspace_datasets` adds generated `workspace_id` and `is_default` columns,
name and creator columns to `agents_memory.scope_datasets`, and a check on the key's shape.
Before upgrading, run this query. It must return 0; otherwise the check fails and the whole
migration run rolls back.

```sql
SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0;
```

### Deploy in this order

1. **Migrate.** `python scripts/platform_deploy.py up` (or `python -m extensions.memory.migrate`
   with the owner DSN) applies `0017_workspace_datasets.sql`. It only adds columns, so a
   running older platform keeps working while it applies.
2. **Platform.** This brings the dataset routes, the `dataset_id` selector on the six tools,
   and search across every dataset.
3. **Gateway.** This brings the Postgres dataset names inside RAGFlow, and
   `PUT /workbench/session` with an optional `dataset_id`.
4. **Workbench assets.** The **Datasets…** dialog and the dataset select in Annotations ship
   with the platform package (`extensions/memory/web/`). Reload open Workbench tabs.

### Roll back in this order

1. Delete every named dataset with
   `DELETE /am/v1/workspaces/{workspace_id}/datasets/{dataset_id}` (or
   `am datasets delete <dataset-id>`). The down file refuses to run while any named dataset
   exists.
2. Redeploy the previous platform and gateway. They ignore the extra columns.
3. Run `extensions/memory/migrations/rollback/0017_workspace_datasets.down.sql` with the
   owner DSN. A renamed default dataset loses its name.

## Row-level security kill switch

Postgres now enforces workspace isolation for the application role, using row-level
security. Two migrations do this: `0018_rls_prepare` adds the policies (switched off), the
checked workspace context and the definer lookups; `0019_rls_enable` switches enforcement
on. The full runbook, the kill switch and the symptoms are in
[Row-level security](row-level-security.md).

### What changes

- **Stale keys are refused by the database too.** This covers a removed member's unrevoked
  team key and any active legacy key (a personal key whose tenant is not its user). The
  platform's membership check already refused them. `0019` refuses to apply while active
  legacy keys exist, so create new keys for those users first.
- **Compose deployments** stop `platform` and `gateway`, then run `up -d --build`. The
  `migrate` service applies 0018 and 0019 before the platform starts. Nothing needs to be
  provisioned again.
- **Maintenance jobs** (retention, projections, tenant reconcile and migration, acceptance
  cleanup) use the owner DSN, which RLS does not restrict.
- **Kill switch.** To turn RLS off without a restart, run
  `extensions/memory/migrations/rollback/0019_rls_enable.down.sql` by hand with
  `psql "$AGENTS_MEMORY_MIGRATE_DSN"` (the owner DSN).
  `python -m extensions.memory.migrate` turns it back on. Both migrations apply forward only.
- **Symptoms.** A missing workspace context shows up as empty results (or a 404), never as
  another workspace's rows. A `500 INTERNAL_ERROR` with SQLSTATE `42501` in the log is a bug
  to report.
- **Acceptance preflight.** It stops with exit 1 unless RLS restricts `AGENTS_MEMORY_DSN`
  (no `BYPASSRLS`) and does not restrict the owner DSN.

### Deploy and roll back

**Deploy:** the pre-flight query returns `0`, then
`python -m extensions.memory.migrate --to 0018_rls_prepare.sql`, deploy this build, then
`python -m extensions.memory.migrate`, then a smoke test. Details are in the runbook.

**Roll back:** run the 0019 kill switch first. Only after the application is back on a
build without RLS, run `rollback/0018_rls_prepare.down.sql`
([migrations README](../../extensions/memory/migrations/README.md#0018-rollback)).

## Removed aliases

In 0.2.x, the old 0.1 names kept working for one release and printed a deprecation notice.
0.3.0 ends that window: every old name now fails. Move scripts and client configs to the
0.2 names first. The full rename table is in
[upgrading to 0.2.0](upgrading-to-0.2.md#old-names-keep-working-through-02x).

| Old | New | A 0.3.0 caller gets |
|---|---|---|
| Root routes `/login`, `/magic-link`, `/auth/password`, `/tenant`, `/provision-key`, `/keys*`, `/teams*`, `/invites*`, `/prompt-templates*`, `/agent`, `/a2a/*`, `/memory/tools*` | `/am/v1/...`: `/auth/session`, `GET /me`, `POST /keys`, `PATCH /teams/{team_id}/members/{user_id}`, `PUT .../retention`, `POST .../retention/runs`, the `*_prompt_template` tools, `POST /agent/messages`, `POST /a2a/peers/{id}/calls`, `/tools...` | 404, no `Deprecation` or `Link` header |
| Gateway `POST /workbench/session`, `POST /workbench/language`; the directory in `GET /workbench/session` | `PUT` of the same paths; `GET /am/v1/workspaces` | 404 with no cookie; the session body has no directory |
| Fields `tenant`, `tenant_id`, `team`, `sub`, `invitee_sub`, `display_name`, `response`, `recorded_memory_id` | `team_id`/`workspace_id`, `user_id`, `name`, `reply`, `memory_id` | only the root routes took them, and they answer 404 |
| MCP tools `recall`, `recall_latest`, `list_my_memory`, `corpus_upload`, `corpus_parse`, `corpus_documents`, `search_corpus`, `list_accessible_workspaces`, `list_my_teams`, `what_have_we_ruled_out`, `provenance_for` | `recall_memory`, `list_memory_threads`, `upload_document`, `parse_document`, `list_documents`, `search_documents`, `list_workspaces`, `list_ruled_out`, `get_provenance` | unknown tool |
| MCP `index_projection_stats` | `am admin index-stats` | unknown tool |
| Arguments `api_key`, `key_alias`, `source`, `threshold`, `namespace`/`thread_id` on `forget`, `dataset_id` outside the six document and annotation tools | request identity, env or keyring; `source_ref`; `forget(memory_id)` | `VALIDATION_ERROR` with `details.fields` |
| `degraded: true` and `reason` in tool results | `warnings[]` | the flags are gone |
| Codes `MEMORY_STORE_UNAVAILABLE`, `TEAM_NOT_FOUND`, `TEAM_KEY_NOT_ALLOWED`, `RATE_LIMIT_EXCEEDED` and `details.legacy_code` | `STORE_UNAVAILABLE`, `WORKSPACE_NOT_AVAILABLE`, `PINNED_KEY_NOT_ALLOWED`, `RATE_LIMITED` | only the new code; no `legacy_code` |
| Warnings `DEPRECATED_NAME`, `IGNORED_ARGUMENT` | none | never emitted |
| Old CLI spellings and Skill verbs (below) | the registry names | exit 2 with a usage line |

### Command line

The 0.1 commands and flags exit 2 with a usage line. Use the new spelling instead:

| Removed | Use |
|---|---|
| `am start`, `am recall`, `am ruled-out <id>`, `am redact-quote` | `am investigations start`, `am investigations recall`, `am ruled-out list`, `am provenance redact` |
| `am remember`, `am forget`, `am recall --cross-scope` | `am memory remember`, `am memory forget`, `am memory recall --all-threads` |
| `am login`, `am logout`, `am keys mint` | `am auth login`, `am auth logout`, `am keys create` |
| `am teams add-member`, `am teams remove-member`, `am teams members <team>` | `am teams members add`, `am teams members remove`, `am teams members list` |
| `am teams retention enforce` | `am teams retention run` |
| `--local`, `--team T`, argv `--api-key` | `--profile local`, `--workspace T`, `--api-key-stdin` or `AGENTS_MEMORY_API_KEY` |
| `--identity`, `--created-by`, `--removed-by`, `--by`; `--thread` | `--as`; `--thread-id` |
| `$AGENTS_MEMORY_TEAM_KEYRING` | `$AGENTS_MEMORY_KEYRING` with `$AGENTS_MEMORY_KEY_ALIAS` |

Two more changes: a bare `am investigations` now prints the group's help instead of listing
investigations, and `--team T` no longer picks a keyring entry (set
`AGENTS_MEMORY_KEY_ALIAS=T` instead).

### Claude Code Skill

The 19 old `memory_client.py` verbs exit 2: `start`, `record-provenance`, `recall`,
`recall-memories`, `ruled-out`, `provenance`, `list`, `workspaces`, `corpus-upload`,
`corpus-parse`, `corpus-documents`, `search-corpus`, `annotation-create`, `annotation-list`,
`annotation-delete`, `prompts-list`, `prompts-create`, `prompts-update` and
`prompts-delete`. Use the tool name with dashes (`recall-memory`, `upload-document`,
`list-prompt-templates`, ...).

The hidden `--api-key` flag is gone; set `AGENTS_MEMORY_API_KEY` instead. `--dataset-id`
exists only on the six document and annotation verbs.

## Module path

The platform package (the :8009 API, the workspace gateway and A2A) moved from the old
`langchain_agent` folder under `extensions/` to `extensions/platform/`. There is no
compatibility shim or re-export: the old dotted module path (ending in `.langchain_agent`)
is now `extensions.platform`. Custom unit files, cron lines and imports that name the old
path must change:

- Start the platform with `python -m extensions.platform`. The `Dockerfile.platform` `CMD`,
  `scripts/start_all.sh` and `scripts/stop_all.sh` already do.
- Start the gateway with
  `python -m uvicorn --factory extensions.platform.gateway.app:create_app`. The
  `web_gateway_app:app` module and the `web_gateway.py` re-export are gone. A customized
  `docker-compose.platform.yml` needs the new `gateway` command.
- Imports become `extensions.platform...`. Logger names (`langchain_agent`) are unchanged,
  so log filters keep working.
- Reinstall an editable checkout (`pip install -e ".[dev]"`) so it sees the new path.

## After 0.3.1: the package is `agents_memory`

The import package was renamed from `extensions` to `agents_memory`, so it no longer collides
with another project's `extensions` package, and the wheel ships only `agents_memory`. Change
custom unit files, cron lines, MCP client configs and imports:

- `python -m extensions.X` becomes `python -m agents_memory.X` (for example
  `python -m agents_memory.platform`, `python -m agents_memory.memory.migrate`,
  `python -m agents_memory.memory mcp serve`). The `am` command is unchanged.
- The gateway starts with
  `python -m uvicorn --factory agents_memory.platform.gateway.app:create_app`.
- The Claude Code Skill folder is `agents_memory/claude-code-skills/agents-memory/`.
  Reinstall it.
- Reinstall an editable checkout (`pip install -e ".[dev]"`) so the `am` entry point and the
  import path follow the rename.

A source checkout keeps a one-file `extensions/` alias, so `python -m extensions.X` still
works there for older commands; an installed wheel has no `extensions` package.

## After 0.3.1: a key's shape and its last use (migration 0025)

- Run `python -m agents_memory.memory.migrate` before you deploy a platform built with
  migration 0025: its key list, `GET /am/v1/keys`, reads the three new columns.
- Nothing is backfilled. A key minted earlier shows no shape (`key_prefix` and `key_last4`
  are null); its `last_used_at` is filled the first time it is used.
- From then on a request that presents a key writes that key's `last_used_at`, at most once
  every five minutes for one key. When the write cannot be made, the error's type is logged
  and the request goes on.
- To undo it, roll the platform back first, then run
  `agents_memory/memory/migrations/rollback/0025_key_shape.down.sql` with the owner DSN
  ([migrations](../../agents_memory/memory/migrations/README.md#rolling-back)). It drops the
  three columns and with them every key's shape and last use.

## After 0.3.1: a citation keeps its own label (migration 0026)

- Run `python -m agents_memory.memory.migrate` before you deploy a platform built with
  migration 0026: its `recall_investigation` reads the new column,
  `claim_provenance.source_label`, to attach each citation to the finding that carries its
  label. A platform from before this change matches a citation by the claim's text only, so it
  runs against the migrated schema unchanged.
- The migration gives the label to a citation that is the only one of its document. A document
  cited for several claims leaves every one of them without a label (which claim the label
  belonged to can no longer be told), and recall matches those citations by text. The same holds
  for a citation that a platform from before 0026 records between the two steps.
- To undo it, roll the platform back first, then run
  `agents_memory/memory/migrations/rollback/0026_claim_provenance_source_label.down.sql` with
  the owner DSN
  ([migrations](../../agents_memory/memory/migrations/README.md#rolling-back)). It drops the
  column, and with it the label of every citation.
