# Dedicated `am_maint` role for maintenance under RLS

- **Recorded:** 2026-11-21 (rescue task
  [P12-8](../plans/2026-11-19-release-rescue/phase-12-rls.md#task-p12-8-kill-switch-gate-runbook-docs-and-030-rc3))
- **Status:** open, low. Deferred from Phase 12; not scheduled.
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
