# Dedicated `am_maint` role for maintenance under RLS

- **Recorded:** 2026-11-21 (rescue task
  [P12-8](../plans/2026-11-19-release-rescue/phase-12-rls.md#task-p12-8-kill-switch-gate-runbook-docs-and-030-rc3))
- **Status:** resolved 2026-11-21 (rescue item R6); see [Resolution](#resolution).
- **Source:** [phase 12 plan](../plans/2026-11-19-release-rescue/phase-12-rls.md) and owner
  decision 16 (maintenance runs over the migration DSN).

## What is wrong

Since 0.3.0 row-level security binds `am_app`, so every cross-tenant maintenance job runs over
the owner DSN (`AGENTS_MEMORY_MIGRATE_DSN`, role `am_migrate`), which bypasses RLS because it
owns the tables. That role also holds DDL rights. The jobs that use it:

- `extensions/memory/retention_job.py` (the compose `retention` service and the cron runbook);
- `extensions/memory/move_projections.py`;
- `extensions/memory/ragflow_tenants_cli.py` (CLI and reconciler; the compose `ragflow-tenants` service);
- `extensions/memory/ragflow_migrate.py` and `extensions/memory/ragflow_migrate_chats.py`;
- the acceptance cleanup (`scripts/acceptance/cleanup.py`) and the Skill selftest
  (`scripts/ci/memory_skill_selftest.py`).

A bug or a leaked credential in any of them can therefore alter the schema, not only read and
write rows across tenants.

## Target

A role `am_maint` with `BYPASSRLS`, DML grants on the `agents_memory` tables those jobs touch,
and no table ownership and no DDL rights. `extensions/memory/provision.py` creates it, a new
`AGENTS_MEMORY_MAINT_DSN` (written by `scripts/gen_secrets.sh`) points at it, and the five
modules plus the acceptance cleanup read that DSN instead of the migration DSN. Adopting it is
a DSN swap: each module already builds its engine in one `_engine()` function.

## Fix prompt

> Add an `am_maint` role (LOGIN, BYPASSRLS, no ownership, DML only on `agents_memory`) to
> `extensions/memory/provision.py` (and the test provisioning in `scripts/ci/run_memory_gates.sh`), generate its password in
> `scripts/gen_secrets.sh` and `secrets.env.example`, and add `AGENTS_MEMORY_MAINT_DSN` to
> `extensions/memory/_dsn.py`. Switch `_engine()` in `retention_job.py`, `move_projections.py`,
> `ragflow_tenants_cli.py`, `ragflow_migrate.py` and `ragflow_migrate_chats.py`, the compose
> `retention` and `ragflow-tenants` services, and the acceptance cleanup to the new DSN. Test
> that `am_maint` sees every tenant's rows with RLS on and that `CREATE TABLE agents_memory.x`
> fails for it. Update `docs/usage/operations.md#row-level-security` and `SECRETS.md`.

## Resolution

Resolved 2026-11-21 (rescue item R6), without a migration: the grants live in provisioning.

- `extensions/memory/provision.py` creates `am_maint` when `AM_MAINT_PASSWORD` is set: `LOGIN`,
  `BYPASSRLS`, `search_path = agents_memory`, `CONNECT`, DML on every table, `SELECT, USAGE` on
  sequences and `EXECUTE` on functions (the triggers call the 0018 definer lookups), granted on
  existing objects and by `am_migrate`'s default privileges on future ones. It owns nothing and
  has no `CREATE`. Inheriting `am_app` was not enough: 0016 revokes `DELETE` on
  `ragflow_tenants`, which the acceptance cleanup needs.
- The role is optional because `BYPASSRLS` needs a superuser owner DSN on Postgres 15 and older
  (16+: an owner holding `BYPASSRLS`), which some managed providers do not give; without it
  provisioning is unchanged.
- `extensions/memory/_dsn.py` adds `AGENTS_MEMORY_MAINT_DSN` and `maint_dsn()`, which falls back
  to the migration DSN and then logs one warning that maintenance runs as the migration role
  (tested in `extensions/memory/test_dsn_secrets.py`). `retention_job`, `move_projections` and `ragflow_migrate` (shared by
  `ragflow_migrate_chats` and `ragflow_tenants_cli`) use it, as does the acceptance cleanup
  (`scripts/acceptance/cleanup.py`) and the acceptance maintenance child env.
- Compose: the `provision` service gets `AM_MAINT_PASSWORD` (written by
  `scripts/platform_deploy.py init`, not `scripts/gen_secrets.sh`, which does not hold the
  platform database passwords); the `retention` and `ragflow-tenants` services carry only the
  maintenance DSN.
- Not switched: the Skill selftest (it mints keys over the owner DSN and has no `_engine()`) and
  `am --profile local` (its operator inventory keeps the owner DSN).
- Tests: `tests/test_provision_postgres.py::test_maint_role_bypasses_rls_without_ddl` (real
  QA Postgres: the role sees both scopes' `ragflow_tenants` rows with RLS on, deletes one,
  and `CREATE TABLE` / `ALTER TABLE` fail with `InsufficientPrivilege`); the memory gates with
  `AM_MAINT_PW` and `AGENTS_MEMORY_MAINT_DSN` set run the maintenance-job tests over `am_maint`.
- Runbook: [`docs/usage/operations.md#row-level-security`](../usage/operations.md#row-level-security);
  secrets: [`SECRETS.md`](../usage/secrets.md).
