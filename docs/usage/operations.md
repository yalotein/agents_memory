# Operations

This is the starting point for operators who run agents-memory day to day. It lists the jobs
to schedule and links to one page per task. Backups and secret rotation are short, so they
are on this page.

## Before you start

Every command on these pages expects `secrets.env` to be filled in and loaded. On first setup,
create it with `./scripts/gen_secrets.sh`. Then load it into your shell:

```bash
set -a; . secrets.env; set +a
```

This exports every value in `secrets.env` to the commands you run next. `source
scripts/secrets.sh` does the same and also fills in a few defaults, such as
`RAGFLOW_BASE_URL`; either works for the commands on these pages. See
[secrets guide](secrets.md) for what each value is.

## Jobs to schedule

The platform has no built-in scheduler. Run these from cron or a systemd timer. All are
compose services with the profile `ops`, so `up` never starts them.

| Job | How often | What it does | Details |
|---|---|---|---|
| `python3 scripts/platform_deploy.py retention` | daily | deletes memories and documents older than each team's retention window, and purges archived teams | [retention](retention.md#scheduled-retention-enforcement) |
| compose service `index-outbox` | every 5 minutes | retries the search-index copies of memories that failed or were dropped; `python -m agents_memory.memory.index_outbox status` shows the backlog and `rebuild --workspace <id>` copies one workspace again | [memory and persistence](../architecture/memory-and-persistence.md) |
| compose service `ragflow-tenants` | every 5 minutes | creates RAGFlow tenants for new workspaces, finishes retirements, checks tokens | [tenants](ragflow-tenants.md#run-reconcile-every-few-minutes) |

## Tasks

Each section below says what the task is and links to the page that covers it.

### CLI profiles and credentials

How `am` picks its server, workspace and access key, where it saves keys, how to sign in, and
which commands ask before they delete something. See [CLI profiles and credentials](cli-profiles.md).

### Scheduled retention enforcement

Set each team's retention window, schedule the daily job, and read its output. See
[Retention and team deletion](retention.md#scheduled-retention-enforcement).

### Team deletion and purge

An owner archives a team, and the next retention run deletes its data and both RAGFlow
datasets. See [Team deletion and purge](retention.md#team-deletion-and-purge).

### RAGFlow provisioner

Create the dedicated RAGFlow admin account that creates workspace tenants. Do this once per
deployment. See [RAGFlow provisioner](ragflow-tenants.md#ragflow-provisioner).

### RAGFlow tenants

Each workspace has its own private space (tenant) in RAGFlow. Check tenant status, rotate
tokens and retire tenants with `python -m agents_memory.memory.ragflow_tenants_cli`. See
[RAGFlow tenants](ragflow-tenants.md#ragflow-tenants).

### Migrating workspaces to their own tenants

Move workspaces created before 0.3.0 out of the shared RAGFlow tenant, with a dry run,
a short write freeze, rollback and a final purge. See
[Migrating workspaces to their own tenants](ragflow-tenants.md#migrating-workspaces-to-their-own-tenants).

### Row-level security

Postgres keeps each workspace's rows apart. Roll it out, check it, and turn it off in an
emergency (the kill switch). See [Row-level security](row-level-security.md).

### Upgrading to 0.1.3

Bind workspaces to their datasets by id and move memory projections into a hidden dataset.
See [Upgrading to 0.1.3](upgrading-to-0.1.3-and-0.2-rc.md#upgrading-to-013).

### Upgrading to 0.2.0-rc1

The interface was renamed; the old names were removed in 0.3.0. See
[Upgrading to 0.2.0-rc1](upgrading-to-0.1.3-and-0.2-rc.md#upgrading-to-020-rc1).

### Upgrading to 0.2.0-rc2

Workbench sessions moved into Postgres, and the rate limits became configurable. See
[Upgrading to 0.2.0-rc2](upgrading-to-0.1.3-and-0.2-rc.md#upgrading-to-020-rc2).

For later releases, see [upgrading to 0.2.0](upgrading-to-0.2.md) and
[upgrading to 0.3.0](upgrading-to-0.3.md).

## Backup and restore

Postgres and RAGFlow together hold one state: Postgres stores the dataset ids, and RAGFlow
stores the documents. Back them up in the same maintenance window.

1. Dump Postgres with the one runbook,
   [database backup and clean-target restore](platform-deployment.md#database-backup-and-clean-target-restore-partial-coverage).
   Dump the whole `agents_memory` schema: the memory lives in its tables, and the event log
   is only an audit trail that cannot rebuild them.
2. In the same window, snapshot RAGFlow's MySQL database and its MinIO object store. The
   documents and both datasets of each workspace live there.

Restore in this order:

1. **Postgres first.** Follow the same runbook. It creates the roles before it loads the
   dump, and `scripts/gate_local.sh` runs the same order as its `restore` drill.
2. **RAGFlow next.** Restore MySQL and MinIO from the matching snapshot, then start RAGFlow.
3. **Check the bindings.** Rerun
   `.venv/bin/python -m agents_memory.memory.move_projections --apply --json` and expect
   `"failures": 0`. This makes every workspace binding and memory projection match the
   restored RAGFlow.

Never pair snapshots from different windows. A `scope_datasets` binding may then point at a
dataset that the RAGFlow snapshot does not have.

## Secrets rotation runbook

Secrets live only in the git-ignored root `secrets.env`. Never commit or quote it. There are
three kinds of secret, and each is rotated differently.

### Local secrets

These are Postgres passwords, A2A fleet keys, and anything else `gen_secrets.sh` generated.

1. Back up the file: `cp secrets.env secrets.env.bak.$(date +%Y%m%d)`. The copy stays in the
   same directory and is still git-ignored.
2. If the secret also exists outside the file, rotate it there first. For example, re-run
   [`../../scripts/provision_postgres.py`](../../scripts/provision_postgres.py) with the new
   `AM_APP_PASSWORD` / `AM_MIGRATE_PASSWORD` and `--reset-passwords` (see
   [accounts.md](accounts.md#provision-the-database)).
3. Regenerate or edit the matching entries in `secrets.env`.
4. Restart everything that read the old value: the agent app
   (`bash scripts/stop_all.sh && bash scripts/start_all.sh`) and any MCP client sessions,
   which read the environment when they start.
5. Re-run the install self-check: `bash scripts/acceptance/run.sh --only investigations`. It
   needs only Postgres (see [acceptance.md](acceptance.md)).
6. Delete the backup once the check passes.

### Provider keys

These are OpenRouter and any other model-provider keys.

1. Rotate the key in the provider's console. This is the only step that actually revokes a
   leaked key.
2. Update the value in `secrets.env`. The CLI and MCP server read it on every run, so they
   need no restart. Restart the agent app if it holds the key in process.
3. Record the rotation date in
   [`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md).
   Old values are treated as compromised until the rotation is confirmed there.

### A2A fleet keys

For the `A2A_*_KEY` values, edit `secrets.env` and the consumers in
`config/test_agents.yaml` together. Then recreate the fleet:

```bash
docker compose -f deploy/docker-compose.test.yml up -d --force-recreate
```
