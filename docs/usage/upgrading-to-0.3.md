# Upgrading to 0.3.0

For operators moving a deployment from 0.2.x to 0.3.0. Phases 9 to 13 of the release rescue ship
together as this one release (owner decision 23); each phase adds its section below. What
shipped is in the [0.3.0 changelog](../changelogs/2026-11-20-release-0.3.0.md).

## Viewer annotations (Phase 9)

- **No migration and no new route family.** The RAGFlow document viewer calls the existing
  `POST /am/v1/tools/{list,create,delete}_annotation` routes through the gateway session
  (`X-AM-Workbench: 1`), which the identity allowlist already covers.
- **Rebuild the RAGFlow web bundle.** The panel lives in `ragflow/web`; a deploy that serves an
  old `dist` shows no panel. The Docker web stage (`Dockerfile.platform --target web`) builds it.
- **Member mode only.** The panel appears only when the served `conf.json` carries
  `workbenchUrl`; the gateway adds it at runtime, so nothing needs configuring.
- **What users see.** Members can select text in the PDF, text and Markdown previewers, choose
  **Annotate**, and browse or delete notes in the **Annotations** panel. Deletes are
  irreversible and audited. See
  [Annotating in the document viewer](workspaces-and-annotations.md#annotating-in-the-document-viewer)
  for the rules and the known limits (one PDF page per selection, CSS Highlight API browser
  versions).

## Shared RAGFlow tenant retired (Phase 10, P10-12)

- **Migrate first.** Run `python -m extensions.memory.ragflow_tenants_cli status --json` and
  upgrade only when `legacy` is `0`. From 0.3.0 a workspace whose RAGFlow tenant is not `active`
  (a legacy binding, a migration in progress, or a scope rolled back with
  `ragflow_tenants_cli rollback`) answers 503 `WORKSPACE_PREPARING` until it is migrated; the
  service key never serves its documents again.
- **The gateway holds no RAGFlow service key.** `docker-compose.platform.yml` no longer passes
  `RAGFLOW_API_KEY` to the gateway; a native gateway ignores it. Keep `RAGFLOW_API_KEY` for the
  platform, which uses it only for the hidden memory datasets.
- **New required settings.** `python scripts/platform_deploy.py check` now fails when
  `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_EMAIL` or
  `RAGFLOW_PROVISIONER_PASSWORD` is empty.
- **Health checks.** Gateway `/healthz` reports `token_keys` (instead of `ragflow_api_key`) as
  failed when `AM_RAGFLOW_TOKEN_KEYS` is missing or does not parse; platform `/ready` answers 503
  `RAGFLOW_UNAVAILABLE` (`tenancy_not_configured`) without the key ring and salt. See
  [platform deployment](platform-deployment.md).

## Per-workspace RAGFlow tenants (Phase 10)

Every personal and team workspace gets its own RAGFlow tenant with a sealed API token, and the
gateway forwards each member request with that token. Commands and statuses:
[RAGFlow provisioner](operations.md#ragflow-provisioner),
[RAGFlow tenants](operations.md#ragflow-tenants) and
[Migrating workspaces to their own tenants](operations.md#migrating-workspaces-to-their-own-tenants).

**Owner decisions behind this phase** (the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md#owner-answers-2026-11-19)):

- **11, tenancy costs.** About 4 Elasticsearch shards per tenant (roughly 250 tenants per ES
  node); every document is re-embedded once during migration; the losses listed below.
- **12, provisioner and secrets.** The RAGFlow admin server listens on `127.0.0.1:9381` only; a
  dedicated provisioner superuser (never the bootstrap admin) creates tenants; `gen_secrets.sh`
  generates `AM_RAGFLOW_TOKEN_KEYS` and `AM_RAGFLOW_TENANT_SALT`. The salt can never be
  rotated, because tenant emails are derived from it.
- **13, windows.** One announced maintenance window: a per-workspace write freeze while its
  documents migrate, and short table locks while the new migrations apply.
- **14, Agents, Memories and Files reopen to members.** See "What members see" below.

**Deploy order:**

1. Back up with `pg_dump -n agents_memory "<owner dsn>" > agents_memory.sql`, snapshot RAGFlow
   in the same window ([Backup and restore](operations.md#backup-and-restore)), and store
   `AM_RAGFLOW_TENANT_SALT` together with the backup. A restore without the salt cannot find
   any tenant again.
2. Set the provisioner (`RAGFLOW_PROVISIONER_EMAIL`, `RAGFLOW_PROVISIONER_PASSWORD`), the key
   ring `AM_RAGFLOW_TOKEN_KEYS` and the salt in `secrets.env` (`./scripts/gen_secrets.sh` fills
   the secrets), create the provisioner superuser and start the loopback admin server.
3. `python scripts/platform_deploy.py up` applies the new migrations (`0016_ragflow_tenants`
   and the later 0.3.0 migrations) and starts the stack.
4. `python -m extensions.memory.ragflow_tenants_cli reconcile` provisions every workspace.
5. Dry run: `python -m extensions.memory.ragflow_tenants_cli migrate --all --json`. Publish
   the per-workspace counts (documents, bytes, chats, searches) before the window.
6. Inside the window: `migrate --all --apply --json`. Writes to a workspace are frozen only
   while its own documents move.
7. `ragflow_tenants_cli status --json` must show `legacy` 0 (and `failed` 0, `migrating` 0)
   before the shared tenant is retired.
8. Deploy 0.3.0 for members and run the acceptance suite.
9. Only after acceptance passes: `ragflow_tenants_cli purge-legacy --all --apply`. A rollback
   needs the legacy datasets, so never purge earlier.

**What is lost in the migration:**

- Manual chunk edits and disabled-chunk flags. Documents are re-parsed and re-embedded in the
  new tenant; the document-level enabled flag survives, per-chunk changes do not.
- Chat messages. RAGFlow cannot recreate them, so each chat's history becomes one Markdown
  file in the owner's personal Files, for current members only. Chats of past members stay
  unattributed and are not exported; a removed member's private chats stay invisible.
- Chat and search embedding (beta) tokens stay off.

**Elasticsearch cost and index drop.** Each tenant adds about 4 ES shards. RAGFlow never drops
a deleted tenant's chunk index: after `ragflow_tenants_cli retire --scope S --delete-user`, run
the index-drop line it prints (`curl -X DELETE "$ES_URL/ragflow_<ragflow user id>"`) against
the RAGFlow Elasticsearch to reclaim the space.

**What members see.** Inside a workspace the RAGFlow navbar and home page show Agents,
Memories and Files again, scoped to that workspace's tenant. All members of a team share its
agents, memories and files, and an agent built by a member who later left keeps running until
an owner deletes it. The API-token dialog and the agent page's "Embed into site" item stay
hidden, and provider settings, connectors and MCP servers stay closed (HTTP 403). Rebuild the
RAGFlow web bundle (`Dockerfile.platform --target web`) so the navbar change is served.

## Several datasets per workspace (Phase 11)

A workspace now holds its default document dataset plus named ones, managed by owners. What
users see: [Datasets](workspaces-and-annotations.md#datasets).

**Owner decision 15** (the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md#owner-answers-2026-11-19)):
at most 20 document datasets per workspace (the default included); create, rename and delete
are owner-only; names are stored in Postgres only, with no RAGFlow rename sync; there is no
per-dataset retention override (retention and team purges cover every dataset).

**Pre-flight.** Migration `0017_workspace_datasets` adds generated `workspace_id` and
`is_default` columns, name and creator columns to `agents_memory.scope_datasets`, and a key-shape
check. Before upgrading, this query must return 0, otherwise the check fails and the whole
migration run rolls back:

```sql
SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0;
```

**Deploy order:**

1. Migrate: `python scripts/platform_deploy.py up` (or `python -m extensions.memory.migrate`
   with the owner DSN) applies `0017_workspace_datasets.sql`. It is additive, so a running
   older platform keeps working while it applies.
2. Platform: the dataset routes, the `dataset_id` selector on the six document and annotation
   tools, and search across every dataset.
3. Gateway: Postgres dataset names inside RAGFlow and `PUT /workbench/session` with an optional
   `dataset_id`.
4. Workbench assets: the **Datasets…** dialog and the Annotations dataset select ship with the
   platform package (`extensions/memory/web/`); reload open Workbench tabs.

**Rollback order:**

1. Delete every named dataset through
   `DELETE /am/v1/workspaces/{workspace_id}/datasets/{dataset_id}` (or `am datasets delete <dataset-id>`).
   The down file refuses while any named row exists.
2. Redeploy the previous platform and gateway; they ignore the extra columns.
3. Run `extensions/memory/migrations/rollback/0017_workspace_datasets.down.sql` with the owner
   DSN. A renamed default dataset loses its name.

## Row-level security (Phase 12)

Postgres now enforces workspace isolation for the application role (SECU-10): migrations
`0018_rls_prepare` (inert policies, the checked context and definer lookups) and
`0019_rls_enable` (enforcement). Runbook, kill switch and symptoms:
[Row-level security](operations.md#row-level-security).

**Behavior changes:**

- A removed member's unrevoked team key and any active legacy key (a personal key whose tenant
  is not its user) are refused by the database as well as by the platform's membership check.
  `0019` refuses to apply while active legacy keys exist; re-mint them first (owner decision 16).
- Compose deployments stop `platform` and `gateway`, then `up -d --build`; the `migrate`
  service applies 0018 and 0019 before the platform starts, with no re-provisioning.
- The maintenance jobs (retention, projections, tenant reconcile and migration, acceptance
  cleanup) run over the owner DSN, which RLS does not bind.
- Kill switch: `rollback/0019_rls_enable.down.sql` over the owner DSN turns RLS off without a
  restart; `python -m extensions.memory.migrate` turns it back on.
- The acceptance preflight stops with exit 1 unless RLS binds `AGENTS_MEMORY_DSN` (no
  `BYPASSRLS`) and does not bind the owner DSN.

**Deploy order:** preflight query `0`, `python -m extensions.memory.migrate --to 0018_rls_prepare.sql`,
deploy this build, `python -m extensions.memory.migrate`, smoke. Details in the runbook.

**Rollback order:** run the 0019 kill switch first. Only after the application is back on a
pre-RLS build, run `rollback/0018_rls_prepare.down.sql`
([migrations README](../../extensions/memory/migrations/README.md#0018-rollback)).

## 0.2 aliases removed (Phase 13)

0.3.0 ends the one-release alias window of 0.2.x (decision D-10). Every old name now fails
instead of printing a deprecation notice, so move scripts and client configs to the 0.2 names
first; the full rename table is in [upgrading to 0.2.0](upgrading-to-0.2.md#old-names-keep-working-through-02x).

- **HTTP (P13-1).** The 0.1 root routes (`/tenant`, `/login`, `/provision-key`, `/keys*`,
  `/teams*`, `/invites*`, `/prompt-templates*`, `/agent`, `/a2a/*`, `/memory/tools*`) answer
  404; use `/am/v1/...`. The gateway's `POST /workbench/session` and `POST /workbench/language`
  answer 404; use `PUT`. Error bodies no longer carry `details.legacy_code`.
- **MCP (P13-1).** The 12 retired tool names (`recall`, `recall_latest`, `list_my_memory`,
  `corpus_upload`, `corpus_parse`, `corpus_documents`, `search_corpus`,
  `list_accessible_workspaces`, `list_my_teams`, `what_have_we_ruled_out`, `provenance_for`,
  `index_projection_stats`) are unknown tools. Any argument outside a tool's schema (`api_key`,
  `key_alias`, `source`, `threshold`, a `dataset_id` outside the six document and annotation
  tools) is `VALIDATION_ERROR`. The `DEPRECATED_NAME` and `IGNORED_ARGUMENT` warnings are gone.
- **CLI (P13-2).** The 0.1 commands exit 2 with a usage line:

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

  A bare `am investigations` now prints the group's help instead of listing investigations.
  `--team T` no longer picks a keyring entry: set `AGENTS_MEMORY_KEY_ALIAS=T`.
- **Skill (P13-2).** The 19 old `memory_client.py` verbs exit 2: `start`, `record-provenance`,
  `recall`, `recall-memories`, `ruled-out`, `provenance`, `list`, `workspaces`,
  `corpus-upload`, `corpus-parse`, `corpus-documents`, `search-corpus`, `annotation-create`,
  `annotation-list`, `annotation-delete`, `prompts-list`, `prompts-create`, `prompts-update`
  and `prompts-delete`. Use the tool name with dashes (`recall-memory`, `upload-document`,
  `list-prompt-templates`, ...). The hidden `--api-key` flag is gone (set
  `AGENTS_MEMORY_API_KEY`), and `--dataset-id` exists only on the six document and annotation
  verbs.

## Platform package moved to `extensions/platform` (Phase 13, P13-3)

The platform package (the :8009 API, the workspace gateway and A2A) moved from the old
`langchain_agent` folder under `extensions/` to `extensions/platform/`. There is no
compatibility shim, so update anything that names the old module path:

- Start the platform with `python -m extensions.platform` (the `Dockerfile.platform` `CMD`,
  `scripts/start_all.sh` and `scripts/stop_all.sh` already do).
- Start the gateway with
  `python -m uvicorn --factory extensions.platform.gateway.app:create_app`; the
  `web_gateway_app:app` module and the `web_gateway.py` re-export are gone. A customized
  `docker-compose.platform.yml` needs the new `gateway` command.
- Imports become `extensions.platform...`. Logger names (`langchain_agent`) are unchanged, so
  log filters keep working.
- Reinstall an editable checkout (`pip install -e .[dev]`) so it sees the new path.
