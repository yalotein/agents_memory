# Row-level security

This page is for operators. It explains how Postgres keeps each workspace's rows apart, how
to roll the protection out, how to turn it off in an emergency, and how to check that it is
working.

A few terms first:

- *Row-level security* (RLS) is a Postgres feature: a policy on a table decides which rows a
  database role may see or change.
- A *context* is the workspace and user that a database connection acts for. Every connection
  the application opens sets one, and the policies use it to filter rows.
- The *application role* `am_app` is the role the platform uses for normal requests. RLS binds
  it.
- The *owner DSN* (`AGENTS_MEMORY_MIGRATE_DSN`) connects as the table owner, `am_migrate`. RLS
  does not bind the owner.
- The *maintenance role* `am_maint` is used by jobs that must work across workspaces, such as
  retention. It bypasses RLS but cannot change the schema.

Before you start, load `secrets.env` as described in
[Operations](operations.md#before-you-start).

## What is protected

From 0.3.0, Postgres enforces workspace isolation for `am_app`. Two migrations do this:

- `0018_rls_prepare` adds the policies, the checked context function `am_set_context` and the
  definer lookups, but enables nothing.
- `0019_rls_enable` turns row-level security on for every `agents_memory` table except
  `schema_migrations`, `gateway_sessions`, `accounts`, `auth_tokens` and `auth_mail_log`.

What the policies cover and what they do not:
[Isolation enforcement](../architecture/team-shared-memory.md#isolation-enforcement).
Migration details:
[migrations README](../../agents_memory/memory/migrations/README.md#0019-enable-and-kill-switch).

## Maintenance role

`am_maint` has `BYPASSRLS`, DML on every `agents_memory` table and EXECUTE on its functions.
It owns nothing and cannot run DDL.

These jobs connect over `AGENTS_MEMORY_MAINT_DSN`, and fall back to the owner DSN when it is
unset: the retention job, `move_projections`, `ragflow_tenants_cli`, `ragflow_migrate`,
`ragflow_migrate_chats` and the acceptance cleanup. The product jobs log a warning each time
they fall back.

`python -m agents_memory.memory.provision` creates the role and its grants when
`AM_MAINT_PASSWORD` is set. It is idempotent, so re-run it after every upgrade. Granting
`BYPASSRLS` needs a superuser owner DSN (on Postgres 16+, an owner that holds `BYPASSRLS` is
enough).

- **Compose:** `python scripts/platform_deploy.py init` appends `AM_MAINT_PASSWORD` to
  `secrets.env`, and the next `up` provisions the role. The `retention` and `ragflow-tenants`
  services use it.
- **Bare metal:** run provision with `AM_MAINT_PASSWORD`, then set
  `AGENTS_MEMORY_MAINT_DSN=postgresql://am_maint:<password>@<host>:5432/agents_memory`.

## Preflight: legacy keys

Once RLS is on, the database refuses an active personal key whose tenant is not its own user.
`0019` refuses to apply while any such key exists. Run this query over the owner DSN:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from agents_memory.api_keys where status='active' and tenant<>user_id and tenant !~ '^team_'"
```

It must print `0`. Otherwise, re-mint those keys inside the maintenance window: create a
replacement key for each holder (`am --profile local --as <user> keys create --json`), hand it
over, and revoke the old one.

## Roll out on bare metal

Do this in one maintenance window.

1. Run the [preflight](#preflight-legacy-keys). It must print `0`.
2. Apply the inert migration with the owner DSN:
   `python -m agents_memory.memory.migrate --to 0018_rls_prepare.sql`. 0018 changes no
   behavior, so the running build keeps working.
3. Deploy this build and restart the platform and the gateway.
4. Run `python -m agents_memory.memory.migrate`. It applies `0019_rls_enable.sql`.
5. Smoke test. User A's `recall_memory` returns A's note, and user B's returns `[]`. A opens a
   workspace dataset through the gateway. Then run
   `psql "$AGENTS_MEMORY_DSN" -Atc "select count(*) from agents_memory.memories"`. It should
   print `0`, because the application role without a context sees nothing.

## Roll out with compose

1. Run the [preflight](#preflight-legacy-keys).
2. `docker compose -f deploy/docker-compose.platform.yml stop platform gateway`
3. `docker compose -f deploy/docker-compose.platform.yml up -d --build`. The `migrate` service
   applies 0018 and 0019 before the platform starts. Nothing is re-provisioned: the existing
   volume, roles and keys are reused.

## Kill switch

To turn RLS off, roll back 0019 by hand over the owner DSN. No restart and no redeploy are
needed:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f agents_memory/memory/migrations/rollback/0019_rls_enable.down.sql
```

This disables row-level security on every table and deletes the 0019 `schema_migrations` row.
`am_set_context` stops checking membership. The application's own checks keep working: the
live principal and the `KeyResolver` membership check on every request.

With RLS off, the platform's `GET /ready` answers `503` with `details.reason` `rls_inactive`
(it also does when the `AGENTS_MEMORY_DSN` role has `BYPASSRLS`), so a load balancer stops
sending traffic. To keep serving while the switch is pulled, set `AM_RLS_OPTIONAL=1` on the
platform and remove it when RLS is back.

To turn RLS back on, run `python -m agents_memory.memory.migrate`.
`scripts/ci/run_memory_gates.sh` rehearses this round trip on every gate run.

## Troubleshooting

### Symptom of a missing context

A code path that reaches the database without a context gets empty results, or a `404`
(`NOT_FOUND`, or `WORKSPACE_NOT_AVAILABLE` on HTTP and MCP). It never gets another
workspace's rows.

A write that a policy refuses is a code defect. It surfaces as `500 INTERNAL_ERROR`, and the
log carries SQLSTATE `42501`. Report it; pulling the kill switch is the stopgap.

### Orphan report

A `claim_content` row with no tenant is invisible to every workspace, so `forget` cannot
redact it. 0019 backfills these rows from their memories and provenance. The count left over
must be `0`:

```bash
psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from agents_memory.claim_content where tenant is null"
```

### Operator inventory

The local CLI sets a checked context for each identity, so `am --profile local --as <user>
teams list` shows that user's own teams, as the API does. The view across all teams is an
operator command that reads `AGENTS_MEMORY_MIGRATE_DSN` (the owner DSN):

```bash
am admin teams list
```

The acceptance preflight (`scripts/acceptance/run.sh --preflight`) also stops with exit 1 when
RLS is inactive for `AGENTS_MEMORY_DSN`, when that role has `BYPASSRLS`, or when RLS binds the
owner DSN.
