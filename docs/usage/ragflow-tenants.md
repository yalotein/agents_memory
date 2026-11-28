# RAGFlow tenants, the provisioner and tenant migration

This page is for operators. It explains how each workspace gets its own private space in
RAGFlow, how to set up the account that creates those spaces, how to watch and maintain them,
and how to move workspaces created before 0.3.0 into their own space.

A few terms first:

- A *workspace* is where documents and memories live. Everyone has a personal workspace, and
  each team has one.
- A *tenant* is a private space inside RAGFlow, with its own user, API key and datasets. From
  0.3.0 every workspace has its own tenant, so one workspace can never read another's files.
- A *dataset* is RAGFlow's container for documents (RAGFlow calls it a knowledge base).
- The *provisioner* is a dedicated RAGFlow admin account that the platform uses to create and
  retire tenants.
- A *legacy* workspace is one created before 0.3.0. Its documents still sit in a dataset of the
  old shared service tenant until you migrate it.

Before you start, load `secrets.env` as described in
[Operations](operations.md#before-you-start). For the upgrade itself, including the decisions
behind tenancy and its costs, see [upgrading to 0.3.0](upgrading-to-0.3.md).

## RAGFlow provisioner

The platform creates tenant users, mints and deletes their API keys, and retires them through
the RAGFlow admin server (`ragflow/admin/server`, port `9381`). It signs in as a dedicated
provisioner superuser (`agents_memory/memory/ragflow_admin.py`). The admin server listens on
loopback only (`ADMIN_SVR_HOST`, default `127.0.0.1`). Never publish it.

Create the provisioner once per deployment with the vendored admin CLI. Never reuse the
bootstrap admin (`admin@ragflow.io`): every admin login rotates that account's session, so
sharing it would sign the operator out of the admin UI on every provisioning call.

1. Generate a password, for example
   `python -c 'import secrets; print(secrets.token_urlsafe(24))'`. Write it and the email to
   `secrets.env`:
   `RAGFLOW_PROVISIONER_EMAIL=am-provisioner@<your-domain>` and
   `RAGFLOW_PROVISIONER_PASSWORD=<password>`.
2. Start the CLI against the admin server:
   `cd ragflow && $RAGFLOW_PYTHON admin/client/ragflow_cli.py -h 127.0.0.1 -p 9381`.
   Sign in as the bootstrap admin when it asks. Its first password is in
   `ragflow/logs/admin_bootstrap_password.txt`, unless `ADMIN_DEFAULT_PASSWORD` was set.
3. In the CLI, run `CREATE USER '<provisioner email>' '<password>';`, then
   `GRANT ADMIN '<provisioner email>';`, then `\q` to quit.
4. Check that the provisioner can sign in, without printing any secret:
   `(source scripts/secrets.sh; .venv/bin/python -c 'import os; from agents_memory.memory.ragflow_admin import RagflowAdmin; print(bool(RagflowAdmin.from_env().user_id(os.environ["RAGFLOW_PROVISIONER_EMAIL"])))')`.
   It should print `True`.

`RAGFLOW_ADMIN_URL` defaults to `http://127.0.0.1:9381` for host runs. Compose runs use
`http://host.docker.internal:9381` (see [platform deployment](platform-deployment.md)). If
either provisioner value is empty, the provisioning client is disabled. It never falls back to
the bootstrap admin.

## RAGFlow tenants

Each workspace's tenant is one row of `agents_memory.ragflow_tenants`
(`agents_memory/memory/ragflow_tenants.py`). The tenant's email is derived from the workspace id
and `AM_RAGFLOW_TENANT_SALT`. Its API token is sealed (encrypted) with the first key of
`AM_RAGFLOW_TOKEN_KEYS`. Without both values tenancy is off, and every document call answers
503 `WORKSPACE_PREPARING`.

Only an `active` tenant serves documents. A workspace in any other status answers 503
`WORKSPACE_PREPARING`, for reads and writes alike, until it becomes `active`.

| Status | Meaning |
|---|---|
| `pending` | requested, not provisioned yet |
| `ready` | provisioned; the workspace still has a legacy shared-tenant dataset to migrate |
| `migrating` | document migration in progress |
| `active` | the workspace uses its own tenant |
| `failed` | the last provisioning attempt failed (`attempts`, `last_error` = error type and HTTP status) |
| `retiring` | purged or retired; every key is deleted, the RAGFlow user still exists |
| `retired` | the RAGFlow user and its data are deleted |

### The tenant commands

All commands run as `python -m agents_memory.memory.ragflow_tenants_cli <command>`. They print
counts and statuses only, never a token. Exit codes:

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | a workspace failed |
| 2 | usage error or missing configuration |
| 4 | the admin server or RAGFlow is unavailable |

| Command | What it does |
|---|---|
| `status [--json]` | Counts per status, plus `legacy`, `items_failed` (failed migration items), `stuck_migrating` (migrating for more than 15 minutes) and `tenants` (every tenant not yet retired, counted against the `ragflow_<user id>` Elasticsearch indexes the deployment plans for; a pending or failed tenant may have no index yet, and a retired tenant's index stays in Elasticsearch until it is dropped, so check `retired` too when `AM_RAGFLOW_ES_URL` is unset). With `AM_RAGFLOW_TENANT_LIMIT` set, the text output prints `tenants: <count>/<limit>` and the JSON carries `tenant_limit` (`null` when unset; a value that is not a positive integer prints a warning on stderr and counts as unset). Needs only the database. |
| `reconcile [--limit N]` | Provisions `pending` and `failed` workspaces, finishes `retiring` ones, and probes `active` ones: a revoked token is re-minted and a changed embedding model profile is re-applied. Prints one JSON line of counts. |
| `rotate-token (--scope S \| --all) [--grace 60]` | Mints a new key, stores it, waits the grace seconds so in-flight calls finish, then deletes the old key. |
| `rekey` | After you prepend a new key id to `AM_RAGFLOW_TOKEN_KEYS`, reseals every token under it and prints `{"resealed": N}`. Drop the old key id only after this. |
| `retire --scope S [--delete-user]` | Retires a personal workspace's tenant (team tenants retire through the [archived-team purge](retention.md#team-deletion-and-purge)). Without `--delete-user` the keys are deleted and the row stays `retiring` for the next `reconcile`. With it, the RAGFlow user and its datasets, agents, chats and searches are deleted and the row becomes `retired`. |

`legacy` counts the workspaces whose default documents dataset is bound and whose tenant is
not `active`, `retiring` or `retired`. Named datasets, and the leftover bindings of retired
workspaces, live in a workspace's own tenant and never count.

### Run `reconcile` every few minutes

The compose `ragflow-tenants` service runs `reconcile`. It has the profile `ops`, so `up` never
starts it. Schedule it from cron:

```cron
# /etc/cron.d/agents-memory-ragflow-tenants: provision and check workspace tenants every 5 minutes
*/5 * * * * root cd /opt/agents_memory && docker compose --project-name agents-memory-platform -f deploy/docker-compose.platform.yml --env-file secrets.env --profile ops run --rm ragflow-tenants >> /var/log/agents-memory-ragflow-tenants.log 2>&1
```

`--project-name` must match the deployment's project (`agents-memory-platform`, or your
`AM_COMPOSE_PROJECT_NAME`). The Compose file defaults to `agents-memory-platform`; if your
deployment uses another name and you leave this out, Compose starts a separate, empty database
instead of using yours.

With a Docker RAGFlow on its own network (`AM_RAGFLOW_DOCKER_NETWORK` set), the override file
`deploy/docker-compose.platform.ragflow.yml` puts this job on that network too, so it reaches
`AM_PLATFORM_RAGFLOW_ADMIN_URL` (for example `http://ragflow-cpu:9381`).

### Reclaim the search index after `retire`

RAGFlow never drops a deleted tenant's chunk index. Set `AM_RAGFLOW_ES_URL` to the RAGFlow
Elasticsearch or OpenSearch URL (credentials in the URL) and `retire`, by hand or from
`reconcile`, drops `ragflow_<ragflow user id>` after it deletes the RAGFlow user and prints
`"index_drop": "dropped"`. A failed drop leaves the tenant `retiring` with its status in
`last_error`, so the next `reconcile` tries again.

Without `AM_RAGFLOW_ES_URL` (or with an Infinity doc engine), `retire` prints an index-drop
line, `curl -X DELETE "$ES_URL/ragflow_<ragflow user id>"`. Run it yourself, or drop the
matching Infinity table, to reclaim the space.

## Migrating workspaces to their own tenants

Workspaces created before 0.3.0 keep their documents in a legacy dataset of the shared service
tenant. They have the status `ready` and are counted by `status --json | jq .legacy`. Until
they are migrated they answer `WORKSPACE_PREPARING`, because the shared service key no longer
serves documents.

The migration (`agents_memory/memory/ragflow_migrate.py`) copies each legacy workspace into its
own tenant. Every command is a dry run until you add `--apply`, and prints counts and ids only.

### 1. Deploy

Deploy 0.3.0 with `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, the provisioner and the
model profile set. Then start the loopback admin server (see
[RAGFlow provisioner](#ragflow-provisioner)). New workspaces become `active` at once; legacy
ones stay `ready` until you migrate them.

### 2. Dry run

```bash
python -m agents_memory.memory.ragflow_tenants_cli migrate --all --json
```

For each workspace this prints the documents and bytes to copy, the memory projections it
skips, and the chats and searches that read the legacy dataset. Memory projections live in the
hidden memory datasets, so they are not copied. A `<uuid>.txt` file counts as a projection
only when its `meta_fields.event_id` is that uuid, so a user file with such a name is copied.

Publish these counts in the release changelog before the maintenance window, so users know
what will move.

### 3. Apply inside the announced window

```bash
python -m agents_memory.memory.ragflow_tenants_cli migrate --all --apply --json [--settle-s 10]
```

For each workspace:

1. The tenant is provisioned.
2. The target dataset is created with the legacy name, chunk method and parser config
   (`tag_kb_ids` remapped or dropped).
3. Pass 1 copies every document, including its meta fields, parser config and enabled flag.
4. The status becomes `migrating`. After `--settle-s` seconds, pass 2 copies what was added
   and deletes what was removed in the meantime.
5. One transaction re-binds the workspace to the new dataset, remaps annotations to the new
   document ids and sets `active`.

A document whose parse fails or takes longer than 10 minutes is a `failed` item. The workspace
then stays `migrating`, and `migrate --scope S --apply` resumes it, redoing only the
unfinished documents. Progress lives in `agents_memory.ragflow_migration_items`; `status`
reports `items_failed` and `stuck_migrating`.

### 4. Chats, searches and history

Once a workspace is `active`, the same `migrate` run moves the shared-tenant chats and saved
searches that read its legacy dataset (`agents_memory/memory/ragflow_migrate_chats.py`). A re-run
on an `active` workspace runs only this step, and `--all` also revisits migrated workspaces.

What migrates:

- Only objects whose owner marker belongs to a **current** member (`memberships`; past members
  in `membership_events` never count). In a personal workspace that is its owner.
- Each such chat is recreated in the workspace tenant over the new dataset, with the same
  prompt and settings. Team chats keep the owner marker, so they stay private per account;
  personal chats lose it. The chat model and rerank model fall back to the tenant default,
  because the service tenant's model rows do not exist there.
- Each such search is recreated with `kb_ids` pointing at the new dataset, `doc_ids` remapped
  through the document items (unmapped ids dropped) and its chat model reset to the tenant
  default.
- RAGFlow cannot recreate chat messages. So each chat's conversations are exported as one
  Markdown file into the owner's **personal** Files, in the folder
  `Chat history (migrated) 聊天记录（已迁移）`. A chat without conversations exports nothing.

What does not migrate:

- Objects whose owner marker matches no current member are **unattributed**. They are neither
  recreated nor exported, so a removed member gets nothing.
- A chat or search that also reads another workspace's dataset is skipped.
- Legacy objects stay in the shared service tenant, which no workspace reads any more.

These report fields are merged into each workspace's result:

| Field | Meaning |
|---|---|
| `chats`, `searches` | recreated in this run |
| `exported` | history files uploaded |
| `unattributed` | objects with no current member as owner |
| `skipped` | `[{id, reason}]`, with the reasons below |

| Skip reason | Meaning |
|---|---|
| `spans_workspaces` | the object also reads another workspace's dataset |
| `personal_tenant_not_active` | the owner's personal tenant is not `active` yet; a later re-run exports it once |
| `ragflow_error` | RAGFlow refused the create; the run exits 1 and a re-run retries |

Progress lives in the `chat`, `search` and `chat_history` items, so a re-run reports zeros
once everything is done.

### 5. Roll back if needed

```bash
python -m agents_memory.memory.ragflow_tenants_cli rollback --scope S [--apply]
```

A rollback freezes the workspace again, copies documents created in the new tenant after the
cutover back to the legacy dataset, re-binds the legacy dataset, reverses the annotation remap
and sets `ready`. The workspace then answers `WORKSPACE_PREPARING` until it is migrated again.

Agents, memories, files, chats, searches and extra datasets created in the new tenant are
listed as `stranded` (kind and id) and never deleted. A later `migrate` reuses the same target
dataset. A rollback that ends with `items_failed` stays `migrating` on the new dataset; re-run
`rollback` to finish it. After `purge-legacy`, a rollback is refused with `legacy_purged`.

### 6. Purge the legacy datasets after acceptance

```bash
python -m agents_memory.memory.ragflow_tenants_cli purge-legacy (--scope S | --all) [--apply]
```

`purge-legacy` deletes a legacy dataset only when the workspace is `active` and every document
item is copied, skipped or deleted. The dry run lists what would go. Run it only after the
release acceptance passes, because a rollback needs the legacy dataset.

The exit codes are the same as for the [tenant commands](#the-tenant-commands). A workspace
that ends with an `error` (or a refused purge) makes the command exit 1, without stopping the
other workspaces of an `--all` run.
