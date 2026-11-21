# 2026-11-21 Dedicated `am_maint` maintenance role (rescue R6)

Resolves [rls-maint-role](../issues/2026-11-21-rls-maint-role.md).

## What changed

- `python -m extensions.memory.provision` creates `am_maint` when `AM_MAINT_PASSWORD` is set:
  `BYPASSRLS`, DML on every `agents_memory` table, sequence use and function EXECUTE, granted on
  existing objects and through `am_migrate`'s default privileges; no ownership, no DDL.
- New `AGENTS_MEMORY_MAINT_DSN` (`extensions/memory/_dsn.py`, `maint_dsn()`). The retention job,
  `move_projections`, `ragflow_tenants_cli`, `ragflow_migrate`, `ragflow_migrate_chats` and the
  acceptance cleanup use it and fall back to `AGENTS_MEMORY_MIGRATE_DSN` when it is unset.
- Compose: `scripts/platform_deploy.py init` appends `AM_MAINT_PASSWORD`; the `provision`
  service creates the role and the `retention` and `ragflow-tenants` services connect as it.
  **Upgrade:** re-run `python scripts/platform_deploy.py init` before the next `up`.

## Why

A bug or leaked credential in a maintenance job could alter the schema, because the jobs ran as
the table owner. `am_maint` keeps the cross-tenant reach the jobs need without DDL rights.

## Evidence

- `tests/test_provision_postgres.py` 8 passed on the QA Postgres, including
  `test_maint_role_bypasses_rls_without_ddl`.
- `scripts/ci/run_memory_gates.sh` on QA slot 2 with `AM_MAINT_PW` and `AGENTS_MEMORY_MAINT_DSN`
  set: 1105 passed, kill-switch rehearsal 12 passed (the five `_engine()` checks connect as
  `am_maint`); without the maint DSN the same five pass as `am_migrate`.
- Live on slot 2 with only the maint DSN: `retention_job` exit 0 (17 teams, `failed: []`),
  `ragflow_tenants_cli status --json` exit 0.
- `tests/test_compose_env.py`, `tests/test_platform_deploy.py`, `tests/acceptance`: 101 passed.

Runbook: [operations: row-level security](../usage/operations.md#row-level-security).
