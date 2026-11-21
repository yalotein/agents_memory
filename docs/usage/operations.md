# Operations — CLI profiles, scheduled retention, team deletion, row-level security, backups, upgrades and secrets rotation

Day-2 operator runbook for the memory platform. Ruled 2026-10-03 (Wave 4, SEC-04/REL-12):
retention runs as an **operator-scheduled job**, not an in-app scheduler; secret rotation is a
documented procedure, not a feature. Prerequisites: `secrets.env` is populated
(`./scripts/gen_secrets.sh` on first setup) and loaded (`set -a; . secrets.env; set +a`).

## CLI profiles and credentials

`am` reads its profiles from `~/.config/agents_memory/config.toml`. Each profile is a
`[profiles.<name>]` table of strings: `mode` (`api` or `local`), `url` (api mode),
`workspace` and `identity` (the local-mode default for `--as`). Two profiles are built in:
`default` (api, `$AGENTS_MEMORY_ORCHESTRATOR_URL` or `http://127.0.0.1:8009`) and `local`
(in process over `AGENTS_MEMORY_DSN`). Any other name is a new api profile until something
saves it. The config file never holds a secret.

- **Profile:** `--profile`, then `$AM_PROFILE`, then `default`.
- **Workspace:** `--workspace`, then `$AM_WORKSPACE`, then the profile's `workspace`, then
  `personal`. `am workspaces use <id>` checks the id against `workspaces list` and saves it
  as the profile's workspace.
- **Key precedence (api mode):** `--api-key-stdin` (the first stdin line), then
  `$AGENTS_MEMORY_API_KEY`, then the keyring entry named by `$AGENTS_MEMORY_KEY_ALIAS` (the ring
  file is `$AGENTS_MEMORY_KEYRING`), then the profile key, then the profile session.
- **Saved credentials:** `~/.config/agents_memory/credentials.json` (mode 0600, keyed by
  profile; `$AGENTS_MEMORY_CREDENTIALS` overrides the path). A 0.1 single-login file is read
  as the `default` profile's key. Its saved `orchestrator_url` is ignored, so set
  `$AGENTS_MEMORY_ORCHESTRATOR_URL` or sign in again.

`am auth login [--email <email>] [--profile <name>]` asks for the password (or reads the
first stdin line when stdin is not a terminal) and opens an 8-hour session through
`POST /am/v1/auth/session`. It reuses the profile's saved key when `GET /am/v1/me` still
answers for the same account, and otherwise creates one (`label: am-cli`). It prints
`Signed in as <email>. Access key <key_id> saved to profile <name>.` and never the key. An
expired session is not refreshed: sign in again. `am auth logout` revokes the saved key
(keep it with `--keep-key`) and the session, then deletes the profile's credentials.

`am keys create` prints the plaintext key once, and only to a terminal. In scripts, use
`--json` (`am --profile local --as <name> keys create --json`, then read `api_key`); without
it, a non-terminal run exits 3 (`VALIDATION_ERROR`) before any request.

**Destructive commands ask first.** `keys revoke`, `auth logout`, `teams delete`, `teams
leave`, `teams transfer`, `teams members remove`, `teams retention run` (not with
`--dry-run`), `memory forget`, `provenance redact`, `annotations delete`, `prompts delete`
and `admin users disable` print a one-line impact before any request. On a terminal they ask
`Continue? [y/N]` (default No); without a terminal, or with `--json`, they need `--yes`, or
they exit 3 with `CONFIRMATION_REQUIRED`. Scripts and cron jobs always pass `--yes`.

**Language.** Human output (impact lines, prompts, table headers, empty states, `error:` and
`hint:` lines) is English or Chinese: `--lang en|zh`, then `$AM_LANG`, then `$LANG` (any
value starting with `zh` means Chinese, anything else English). `--json` output is never
localized: the result as is, and the error envelope with both `message` and `message_zh`.

The 0.1 spellings were removed in 0.3.0 and now fail with a usage error (exit 2); the old to
new table is in [upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases-phase-13).
`$AGENTS_MEMORY_DEMO_KEY` is no longer read.

## Scheduled retention enforcement

Retention windows are set per team by a team owner
(`am teams retention set <team-id> <days> [--document-days <days>]`; on the host,
`am --profile local --as <owner> teams retention set <team-id> <days>`). **Enforcement is manual/scheduled** — the
platform deliberately ships no in-process scheduler (pilot ruling; revisit if multi-operator
scheduling becomes a requirement). Run the all-teams retention job daily from cron or a
systemd timer. `scripts/platform_deploy.py retention` runs the compose `retention` service
(profile `ops`, never started by `up`), which enforces every team with a policy, archived
teams included, as actor `ops-retention`:

```cron
# /etc/cron.d/agents-memory-retention — purge expired memories + team corpus docs, daily 03:17
17 3 * * * root cd /opt/agents_memory && python3 scripts/platform_deploy.py retention >> /var/log/agents-memory-retention.log 2>&1
```

The job prints one JSON document: `teams` (the per-team summaries), `purged` (memories plus
documents over all teams) and `failed` (`[{"team", "error"}]`, the error being an exception
type or `failures`; messages are never echoed). It exits 0 when `failed` is empty and 1
otherwise. Without `RAGFLOW_API_KEY` it warns `RAGFLOW_UNCONFIGURED` on stderr, and every
expired memory stays for the next run as an index failure. Outside compose, run
`python -m extensions.memory.retention_job --by <actor>` with the owner DSN `AGENTS_MEMORY_MIGRATE_DSN` set. For one
team, run `am teams retention run <team-id> --yes` (`--dry-run` previews).

Semantics (0.1.3):

- **Memories** older than the team's window are purged (index copy first, then the store
  row, then audit events).
- **Documents are purged only when the owner opted in with `--document-days`.** Then team
  corpus documents whose RAGFlow `create_time` outlives that window are deleted (document
  delete first, then the audit event; the dataset always survives). Policies created before
  0.1.3 have no document window, so they keep documents.
- **Annotations** are purged with their document, by age (older than the memory window), and
  as orphans: on a complete listing of the team dataset, annotations on documents that are no
  longer listed go. Annotations in other datasets are never orphan-swept.
- The summary reports `memories`, `documents` and `annotations_purged` (matches) next to the
  deletion counters `purged`, `corpus_purged`, `index_failures` and `corpus_failures`.

Bounded committing batches; **idempotent — safe to rerun**. The `--as` user is recorded as
the actor in the run's audit summary. Teams with no policy are a no-op, so the job is safe
even before every team sets a window. The library entry point
`retention.enforce_team_retention` is a dry run by default (it only counts and writes
nothing); `am teams retention run <team-id>` and `POST /am/v1/teams/{team_id}/retention/runs`
with `confirm_team_id` run for real (`--dry-run` and the HTTP default only count).

Evidence that the mechanism works end-to-end: the `retention` scenario of the
[acceptance suite](acceptance.md) (`bash scripts/acceptance/run.sh --only retention`).

## Team deletion and purge

Deleting a team is two steps: an owner **archives** it now, and the **next retention run**
purges its data. There is no hard delete and no trigger.

**Archive** (`team_lifecycle.archive_team`; the HTTP route arrives in P4-6). The owner types
the team's name (or its id) as `confirm_name`; only surrounding whitespace and Unicode
normalization (NFC) are forgiven. In one transaction it:

- stamps `teams.archived_at` / `archived_by`; from then on the team is gone for every team
  verb (`TeamNotFoundError`) and from `am teams list` and the members' team lists;
- revokes every active team key (`revoked_reason = 'team_deleted'`) and every pending invite;
- deletes every membership (the 0006 trigger writes one `membership_events` revoke row each);
- sets the team policy to `retention_days = 1`, `document_retention_days = 1`.

A member gets `OwnerRequiredError`; a non-member, an unknown or an already archived team gets
the closed `TeamNotFoundError`; a wrong name gets `ValidationError` (`field: confirm_name`) and
changes nothing.

**Purge.** Archived teams no longer appear in `am teams list`, so a cron loop over that list
skips them. Run enforcement on the archived team id explicitly (it is in the archive result,
or `select tenant from agents_memory.teams where archived_at is not null`). For an archived
team both retention windows are zero, so everything goes:

- memories, opted-in documents and annotations as in a normal run;
- then every remaining row of the team in `claim_provenance`, `sources`, `findings`,
  `ruled_out`, `prompt_templates` and `document_annotations`, plus orphaned `claim_content`;
- then, only when the run had `failures == 0` and a complete corpus listing, **both RAGFlow
  datasets** (documents and hidden memory) are deleted, and each binding in `scope_datasets` is
  dropped once its dataset is gone. A failed dataset delete keeps the binding, so the next run
  retries it; a dataset that is already gone counts as deleted.

The `investigation_events` ledger survives by design (its payloads hold structure, not
content). The summary adds `archived`, `rows_purged` and `datasets_deleted`.

Preview first with `am --profile local --as ops teams retention run <team-id> --dry-run --json`,
or the library call, which is a dry run by default and reports would-be counts without
writing anything:

```bash
.venv/bin/python - <<'PY'
from extensions.memory import db, retention
from extensions.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo
from extensions.memory.ragflow_index import RagflowIndex
engine = db.create_engine(resolve_dsn(MIGRATE_DSN_ENV))  # owner DSN: "ops" is not a member
print(retention.enforce_team_retention(engine, RagflowIndex.from_env(bindings=MemoryRepo(engine)),
                                       team="<team-id>", actor="ops"))
PY
```

The real run is `am --profile local --as ops --yes --json teams retention run <team-id>`.
In local mode this verb runs over the all-teams job's DSN, `AGENTS_MEMORY_MAINT_DSN` (else the
owner DSN `AGENTS_MEMORY_MIGRATE_DSN`), because an archived team has no members left; `--as` is
only the recorded actor. In Compose, run it in the `retention` service, which carries that DSN.

## RAGFlow provisioner

From 0.3.0 every workspace gets its own RAGFlow tenant. The platform creates those tenant
users, mints and deletes their API keys and retires them through the RAGFlow admin server
(`ragflow/admin/server`, port `9381`), signed in as a dedicated provisioner superuser
(`extensions/memory/ragflow_admin.py`). The admin server listens on loopback only
(`ADMIN_SVR_HOST`, default `127.0.0.1`); never publish it.

Create the provisioner once per deployment with the vendored admin CLI. Never reuse the
bootstrap admin (`admin@ragflow.io`): every admin login rotates that account's session, so
sharing it would sign the operator out of the admin UI on every provisioning call.

1. Generate a password, for example `python -c 'import secrets; print(secrets.token_urlsafe(24))'`,
   and write it with the email to `secrets.env`:
   `RAGFLOW_PROVISIONER_EMAIL=am-provisioner@<your-domain>` and `RAGFLOW_PROVISIONER_PASSWORD=<password>`.
2. Start the CLI against the admin server and sign in as the bootstrap admin when prompted
   (its first password is in `ragflow/logs/admin_bootstrap_password.txt` unless
   `ADMIN_DEFAULT_PASSWORD` was set):
   `cd ragflow && $RAGFLOW_PYTHON admin/client/ragflow_cli.py -h 127.0.0.1 -p 9381`
3. In the CLI run `CREATE USER '<provisioner email>' '<password>';` and then
   `GRANT ADMIN '<provisioner email>';`, then `\q`.
4. Check the sign-in without printing secrets:
   `(source scripts/secrets.sh; .venv/bin/python -c 'import os; from extensions.memory.ragflow_admin import RagflowAdmin; print(bool(RagflowAdmin.from_env().user_id(os.environ["RAGFLOW_PROVISIONER_EMAIL"])))')`
   prints `True`.

`RAGFLOW_ADMIN_URL` defaults to `http://127.0.0.1:9381` for host runs; compose runs use
`http://host.docker.internal:9381` (see [platform deployment](platform-deployment.md)).
With either provisioner value empty the client is disabled; it never falls back to the
bootstrap admin.

## RAGFlow tenants

Each workspace's tenant is one row of `agents_memory.ragflow_tenants`
(`extensions/memory/ragflow_tenants.py`). The tenant email is derived from the workspace id
and `AM_RAGFLOW_TENANT_SALT`; the API token is sealed with the first key of
`AM_RAGFLOW_TOKEN_KEYS`. Without both values tenancy is off. Statuses:

| Status | Meaning |
|---|---|
| `pending` | requested, not provisioned yet |
| `ready` | provisioned; the workspace still has a legacy shared-tenant dataset to migrate |
| `migrating` | document migration in progress; writes are frozen |
| `active` | the workspace uses its own tenant |
| `failed` | the last provisioning attempt failed (`attempts`, `last_error` = error type and HTTP status) |
| `retiring` | purged or retired; every key is deleted, the RAGFlow user still exists |
| `retired` | the RAGFlow user and its data are deleted |

Commands (`python -m extensions.memory.ragflow_tenants_cli`; exit 0 ok, 1 a scope failed,
2 usage or missing configuration, 4 the admin server or RAGFlow is unavailable):

- `status [--json]`: counts per status, plus `legacy` (workspaces whose default documents
  dataset is bound and whose tenant is not `active`, `retiring` or `retired`; named datasets and
  retired workspaces' leftover bindings live in a workspace's own tenant and never count), `items_failed` (failed migration items) and
  `stuck_migrating` (migrating for more than 15 minutes). Needs only the database.
- `reconcile [--limit N]`: provisions `pending` and `failed` workspaces, finishes `retiring`
  ones, and probes `active` tokens (a revoked token is re-minted) and model profiles (a
  changed embedding profile is re-applied). Prints one JSON line of counts. Run it every
  few minutes; the compose `ragflow-tenants` service (profile `ops`, never started by `up`)
  runs it:

  ```cron
  # /etc/cron.d/agents-memory-ragflow-tenants: provision and check workspace tenants every 5 minutes
  */5 * * * * root cd /opt/agents_memory && docker compose -f docker-compose.platform.yml --env-file secrets.env --profile ops run --rm ragflow-tenants >> /var/log/agents-memory-ragflow-tenants.log 2>&1
  ```

- `rotate-token (--scope S | --all) [--grace 60]`: mints a new key, stores it, waits the
  grace seconds so in-flight calls finish, then deletes the old key.
- `rekey`: after prepending a new key id to `AM_RAGFLOW_TOKEN_KEYS`, reseals every token
  under it and prints `{"resealed": N}`. Drop the old key id only after this.
- `retire --scope S [--delete-user]`: retires a personal workspace's tenant (team tenants
  retire through the archived-team purge). Without `--delete-user` the keys are deleted and
  the row stays `retiring` for the next `reconcile`; with it the RAGFlow user and its
  datasets, agents, chats and searches are deleted and the row becomes `retired`.

RAGFlow never drops a deleted tenant's chunk index. `retire` prints an index-drop line,
`curl -X DELETE "$ES_URL/ragflow_<ragflow user id>"`; run it against the RAGFlow
Elasticsearch (or the matching OpenSearch/Infinity table) to reclaim the space.

## Migrating workspaces to their own tenants

Workspaces created before 0.3.0 keep their documents in a legacy dataset of the shared
service tenant (`ready` status, counted by `status --json | jq .legacy`). The migration
(`extensions/memory/ragflow_migrate.py`) copies each one into the workspace's own tenant.
Every command is a dry run until `--apply` is given, and prints counts and ids only.

1. **Deploy order.** Deploy 0.3.0 with `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`,
   the provisioner and the model profile set, then start the loopback admin server
   (see [RAGFlow provisioner](#ragflow-provisioner)). New workspaces become `active` at once;
   legacy ones stay `ready` and keep working on the shared tenant.
2. **Dry run first.** `python -m extensions.memory.ragflow_tenants_cli migrate --all --json`
   prints, per workspace, the documents and bytes to copy, the memory projections skipped
   (they live in the hidden memory datasets; a `<uuid>.txt` counts as a projection only when
   its `meta_fields.event_id` is that uuid, so a user file with such a name is copied) and the chats and searches that read the legacy
   dataset. Publish these counts in the 0.3.0 changelog before the window (owner decision 11).
3. **Apply inside the announced window** (owner decision 13):
   `migrate --all --apply --json [--settle-s 10]`. Per workspace: the tenant is provisioned,
   the target dataset is created with the legacy name, chunk method and parser config
   (`tag_kb_ids` remapped or dropped), and pass 1 copies every document (meta fields, parser
   config and the enabled flag included) while traffic stays on the legacy dataset. Then the
   **write freeze** starts: the status becomes `migrating`, document writes answer
   `WORKSPACE_PREPARING` (reads continue), and after `--settle-s` seconds pass 2 copies what
   was added and deletes what was removed meanwhile. One transaction then re-binds the
   workspace to the new dataset, remaps annotations to the new document ids and sets
   `active`. A document whose parse fails or takes longer than 10 minutes is a `failed`
   item: the workspace stays `migrating` (writes frozen) and `migrate --scope S --apply`
   resumes it, redoing only the unfinished documents. Progress lives in
   `agents_memory.ragflow_migration_items`; `status` reports `items_failed` and
   `stuck_migrating`.
4. **Chats, searches and history** (`extensions/memory/ragflow_migrate_chats.py`). Once a
   workspace is `active`, the same `migrate` run moves the shared-tenant chats and saved
   searches that read its legacy dataset; a re-run on an `active` workspace (and `--all`,
   which also revisits migrated workspaces) runs only this step. What migrates:
   - Only objects whose owner marker belongs to a **current** member (`memberships`; past
     members in `membership_events` never count). In a personal workspace that is its owner.
   - Each such chat is recreated in the workspace tenant over the new dataset with the same
     prompt and settings. Team chats keep the owner marker, so they stay private per account;
     personal chats lose it. The chat model and rerank model fall back to the tenant default
     (the service tenant's model rows do not exist there).
   - Each such search is recreated with `kb_ids` pointing at the new dataset, `doc_ids`
     remapped through the document items (unmapped ids dropped) and its chat model reset to
     the tenant default.
   - RAGFlow cannot recreate messages, so each chat's conversations are exported as one
     Markdown file into the owner's **personal** Files, folder
     `Chat history (migrated) 聊天记录（已迁移）`. A chat without conversations exports nothing.

   What does not migrate: objects whose marker matches no current member are
   **unattributed** (neither recreated nor exported; a removed member gets nothing), and a
   chat or search that also reads another workspace's dataset is skipped. Legacy objects
   stay in the shared tenant until P10-12 retires it. Report fields, merged into the
   workspace's result: `chats` and `searches` (recreated in this run), `exported` (history
   files uploaded), `unattributed`, and `skipped: [{id, reason}]` with reason
   `spans_workspaces`, `personal_tenant_not_active` (the owner's personal tenant is not
   `active` yet; a later re-run exports it once) or `ragflow_error` (RAGFlow refused the
   create; the run exits 1 and a re-run retries). Progress lives in the `chat`, `search` and
   `chat_history` items, so a re-run reports zeros once everything is done.
5. **Rollback.** `rollback --scope S [--apply]` freezes writes again, copies documents
   created in the new tenant after cutover back to the legacy dataset, re-binds the legacy
   dataset, reverses the annotation remap and sets `ready`. Agents, memories, files, chats,
   searches and extra datasets created in the new tenant are listed as `stranded` (kind and
   id) and never deleted. A later `migrate` reuses the same target dataset. A rollback that
   ends with `items_failed` stays `migrating` on the new dataset; re-run `rollback` to finish
   it. After `purge-legacy` a rollback is refused with `legacy_purged`.
6. **Purge only after acceptance.** `purge-legacy (--scope S | --all) [--apply]` deletes a
   legacy dataset only when the workspace is `active` and every document item is copied,
   skipped or deleted; the dry run lists what would go. Run it after the release acceptance
   passes, since a rollback needs the legacy dataset.

Exit codes are as above; a workspace that ends with an `error` (or a refused purge) makes
the command exit 1 without stopping the other workspaces of an `--all` run.

## Row-level security

From 0.3.0, Postgres enforces workspace isolation for the application role `am_app`
(SECU-10). Migration `0018_rls_prepare` adds the policies, the checked context function
`am_set_context` and the definer lookups without enabling anything; `0019_rls_enable` turns
row-level security on for every `agents_memory` table except `schema_migrations`,
`gateway_sessions`, `accounts`, `auth_tokens` and `auth_mail_log`. The table owner
(`am_migrate`, the owner DSN) is not bound by the policies; the cross-tenant maintenance jobs
run as `am_maint` (below). What the policies cover and what they do not:
[Isolation enforcement](../architecture/team-shared-memory.md#isolation-enforcement).
Migration details: [migrations README](../../extensions/memory/migrations/README.md#0019-enable-and-kill-switch).

**Maintenance role.** `am_maint` has `BYPASSRLS`, DML on every `agents_memory` table and EXECUTE
on its functions, but owns nothing and cannot run DDL. The retention job, `move_projections`,
`ragflow_tenants_cli`, `ragflow_migrate`, `ragflow_migrate_chats` and the acceptance cleanup
connect over `AGENTS_MEMORY_MAINT_DSN`; when it is unset they fall back to the owner DSN.
`python -m extensions.memory.provision` creates the role and its grants when `AM_MAINT_PASSWORD`
is set (idempotent, re-run after upgrading); `BYPASSRLS` needs a superuser owner DSN (Postgres
16+: an owner holding `BYPASSRLS`). Compose: `python scripts/platform_deploy.py init` appends
`AM_MAINT_PASSWORD` to `secrets.env`, and the next `up` provisions the role; the `retention` and
`ragflow-tenants` services use it. Bare metal: run provision with `AM_MAINT_PASSWORD`, then set
`AGENTS_MEMORY_MAINT_DSN=postgresql://am_maint:<password>@<host>:5432/agents_memory`.

**Preflight: legacy keys.** An active personal key whose tenant is not its own user is refused
by the database once RLS is on, and `0019` refuses to apply while any exist. This query, run
over the owner DSN, must print `0`:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from agents_memory.api_keys where status='active' and tenant<>user_id and tenant !~ '^team_'"
```

Otherwise re-mint those keys inside the maintenance window (owner decision 16): create a
replacement key for each holder (`am --profile local --as <user> keys create --json`), hand it
over, and revoke the old one.

**Bare-metal order** (one maintenance window, owner decision 13):

1. Run the preflight above; it must print `0`.
2. `python -m extensions.memory.migrate --to 0018_rls_prepare.sql` with the owner DSN. 0018 is
   inert, so the running build keeps working.
3. Deploy this build and restart the platform and gateway.
4. `python -m extensions.memory.migrate` applies `0019_rls_enable.sql`.
5. Smoke: user A's `recall_memory` returns A's note, user B's returns `[]`, and A opens a
   workspace dataset through the gateway. `psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.memories"`
   prints `0` (the app role without a context sees nothing).

**Compose order:**

1. Run the preflight above.
2. `docker compose -f docker-compose.platform.yml stop platform gateway`
3. `docker compose -f docker-compose.platform.yml up -d --build`. The `migrate` service applies
   0018 and 0019 before the platform starts. There is no re-provisioning: the existing
   volume, roles and keys are reused.

**Kill switch.** Turning RLS off is a hand-run rollback of 0019 over the owner DSN, with no
restart and no redeploy:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f extensions/memory/migrations/rollback/0019_rls_enable.down.sql
```

It disables row-level security on every table and deletes the 0019 `schema_migrations` row.
`am_set_context` stops checking membership, while the application checks (the live principal
and `KeyResolver` membership on every request) keep working. `python -m extensions.memory.migrate`
turns RLS back on. `scripts/ci/run_memory_gates.sh` rehearses this round trip on every gate run.

**Symptom of a missing context.** A code path that reaches the database without a context gets
empty results, or a `404` (`NOT_FOUND`, or `WORKSPACE_NOT_AVAILABLE` on HTTP and MCP), never
another workspace's rows. A write that a policy refuses is a code defect: it surfaces as
`500 INTERNAL_ERROR` and the log carries SQLSTATE `42501`. Report it; pulling the kill switch
is the stopgap.

**Orphan report.** A `claim_content` row with no tenant is invisible to every workspace, so
`forget` cannot redact it. 0019 backfills these from their memories and provenance; the count
left over must be `0`:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from agents_memory.claim_content where tenant is null"
```

**Operator inventory.** The local CLI sets a checked context per identity, so a cross-team view
runs over the owner DSN:
`AGENTS_MEMORY_DSN="$AGENTS_MEMORY_MIGRATE_DSN" am --profile local --as <owner> teams list`.
The acceptance preflight (`scripts/acceptance/run.sh --preflight`) also stops with exit 1 when
RLS is inactive for `AGENTS_MEMORY_DSN`, when that role has `BYPASSRLS`, or when RLS binds the
owner DSN.

## Backup and restore

Postgres and RAGFlow hold one logical state, so back them up in the same maintenance window:

1. `pg_dump -n agents_memory "<owner dsn>" > agents_memory.sql` (schema `agents_memory` only).
2. In the same window, snapshot RAGFlow's MySQL database and its MinIO object store (the
   documents and both datasets per workspace live there; Postgres stores only the dataset ids).

Restore in this order:

1. Postgres first (`psql "<owner dsn>" -f agents_memory.sql` into a database without an `agents_memory` schema), then apply
   any newer migrations with `python -m extensions.memory.migrate`.
2. RAGFlow next: restore MySQL and MinIO from the matching snapshot, then start RAGFlow.
3. Rerun `.venv/bin/python -m extensions.memory.move_projections --apply --json` and expect
   `"failures": 0`, so every workspace binding and memory projection matches the restored
   RAGFlow.

Never pair snapshots from different windows: a `scope_datasets` binding may then point at a
dataset the RAGFlow snapshot does not have.

## Upgrading to 0.1.3

0.1.3 binds each workspace to its RAGFlow datasets by id (migration 0012) and moves memory
projections (`<event_id>.txt`) out of the workspace documents dataset into a hidden
per-workspace memory dataset (`agent-memory::<scope>::memory`) that the gateway never pins and
`list_workspaces` never returns. Until the move runs, old projections stay visible in the
documents dataset. Run once per deployment, with `secrets.env` loaded:

1. Migrate: `AGENTS_MEMORY_MIGRATE_DSN=<migrate dsn> .venv/bin/python -m extensions.memory.migrate`.
2. Dry run: `.venv/bin/python -m extensions.memory.move_projections --json`. It writes nothing
   (no `scope_datasets` rows, no RAGFlow calls that change data) and prints the counts it would
   apply: `scopes`, `bound`, `moved`, `deleted_stale`, `failures` and
   `unbound_with_annotations` (workspaces with annotations but no legacy dataset).
3. Apply: `.venv/bin/python -m extensions.memory.move_projections --apply --json`. Expect
   `"failures": 0`. A live projection is copied to the memory dataset before its documents copy
   is deleted; a projection of a forgotten or redacted event is deleted; user files are never
   touched. The exit code is 1 when `failures > 0` or `RAGFLOW_API_KEY` is not set.
   A failed projection keeps its documents copy; rerun `--apply` until `failures` is 0.
4. Restart the platform and the gateway, so no process holds a cached pre-move dataset.
5. Rerun `--apply --json` and expect `"moved": 0` and `"deleted_stale": 0`.

A legacy dataset name already bound to another workspace (squatted) is never bound or touched;
that workspace gets a fresh dataset on its next write.

## Upgrading to 0.2.0-rc1

0.2.0-rc1 has no migration. It renames the interface; every old name kept working until 0.3.0,
which removed them ([upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases-phase-13)), and
signalled its deprecation (HTTP `Deprecation` and `Link` headers, MCP `DEPRECATED_NAME`
warning, CLI and Skill stderr line). Change these before 0.3.0:

1. **MCP client configs:** `python -m extensions.memory` becomes
   `python -m extensions.memory mcp serve` (or `am mcp serve`). Tool schemas no longer take
   `api_key` or `key_alias`; the key comes from `AGENTS_MEMORY_API_KEY`, or
   `AGENTS_MEMORY_KEY_ALIAS` over `AGENTS_MEMORY_KEYRING`. `tools/list` shows 26 tools; the 12
   retired names stay callable.
2. **Retention:** `POST /teams/{t}/retention/enforce` is now a dry run. Apply with
   `POST /am/v1/teams/{t}/retention/runs` with `{"dry_run": false, "confirm_team_id": "<team-id>"}`, or
   `am teams retention run <team> --yes`.
3. **HTTP clients:** move to `/am/v1/...` (the `Link` header on each old route names its
   successor). Errors are one envelope, `{"error": {"code", "message", "message_zh",
   "request_id", "details"}}`; the old code is in `details.legacy_code` for 0.2.x.
4. **Skill:** the folder moved from `extensions/claude-code-skills/memory/` to
   `extensions/claude-code-skills/agents-memory/`; reinstall it.
5. **CLI scripts:** use the noun-verb tree (`am --help`), profiles (above) and `--yes` on
   destructive commands in non-interactive runs.

## Upgrading to 0.2.0-rc2

1. **Migration 0015** (`agents_memory.gateway_sessions`): run `python -m extensions.memory.migrate`
   with the migration DSN. Its hand-run rollback is
   `extensions/memory/migrations/rollback/0015_gateway_sessions.down.sql`.
2. **Gateway database access:** the gateway now keeps Workbench sessions in Postgres and needs
   `AGENTS_MEMORY_DSN`. Without it every `/workbench/session` route answers 503
   `STORE_UNAVAILABLE`. Sessions survive a gateway restart (8 h, 5 per account).
3. **No external identity provider:** delete the old external-auth settings from `secrets.env`.
   Accounts are native (`am admin users create --email <email>`); a Workbench sign-in never
   creates an access key.
4. **Rate limits:** every Workbench request reaches the platform from the gateway's address, so
   all browser users share one per-IP budget (default 50 per minute, 100 per minute overall). For
   a team deployment set `RATE_LIMIT_IP_PER_MINUTE` and `RATE_LIMIT_PER_MINUTE` in `secrets.env`;
   `RATE_LIMIT_PER_SECOND` and `RATE_LIMIT_BURST_SIZE` also apply.
5. **Language:** `PUT /workbench/language` sets the `am_ui_language` cookie that RAGFlow's
   language menu also sets (the old `POST` was removed in 0.3.0).

## Secrets rotation runbook

Two classes, different procedures. The golden rule stands: secrets live only in the
git-ignored root `secrets.env`; never commit or quote it.

**Local secrets** (Postgres passwords, A2A fleet keys, anything `gen_secrets.sh` generated):

1. `cp secrets.env secrets.env.bak.$(date +%Y%m%d)` (same directory, still git-ignored).
2. Rotate the underlying credential first where one exists outside the file — e.g.
   re-run [`../../scripts/provision_postgres.py`](../../scripts/provision_postgres.py) with the
   new `AM_APP_PASSWORD` / `AM_MIGRATE_PASSWORD` and `--reset-passwords` (see
   [accounts.md](accounts.md#provision-the-database)).
3. Regenerate or edit the matching entries in `secrets.env`.
4. Restart consumers: the agent app (`bash scripts/stop_all.sh && bash scripts/start_all.sh`),
   and any MCP client sessions (they read env at spawn).
5. Re-run the install self-check: `bash scripts/acceptance/run.sh --only investigations`
   (needs only Postgres; see [acceptance.md](acceptance.md)).
6. Delete the backup once green.

**Provider keys** (OpenRouter and any future LLM-provider keys):

1. Rotate at the provider console — this is the only step that actually revokes a leaked key.
2. Update the value in `secrets.env`; no restart needed for CLI/MCP (read per invocation),
   restart the agent app if it holds the key in process.
3. Record the rotation date in
   [`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md)
   — historical values are treated as compromised until rotation is confirmed there.

**A2A fleet keys** (`A2A_*_KEY`): edit `config/test_agents.yaml` consumers +
`secrets.env` together, then `docker compose -f docker-compose.test.yml up -d --force-recreate`.
