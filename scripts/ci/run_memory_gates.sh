#!/usr/bin/env bash
# Run the agents_memory hard-gate tests (cross-tenant isolation + idempotency +
# DSN-down) against a Postgres. Used by:
#   * scripts/gate_local.sh     (memory-gates step)
#   * a developer locally        (point it at any throwaway Postgres)
#
# It is deliberately self-contained: provision roles+schema (python -m
# agents_memory.memory.provision), apply migrations as
# am_migrate (through 0019_rls_enable), then run the gate tests serially as am_app.
# The tests themselves wrap every write in a transaction that is rolled back, so
# they never leave rows behind. Last step, the RLS kill-switch rehearsal (SECU-10):
# apply the 0019 rollback file with psql, assert no agents_memory table
# keeps row security, re-apply 0019 with migrate, and rerun the isolation and
# catalog tests. Needs psql on PATH.
#
# Required env (all are throwaway CI-local values, NEVER real secrets):
#   PGHOST PGPORT                         - where the test Postgres listens
#   SUPERUSER_DSN                         - superuser DSN for provisioning; also exported
#                                           as AGENTS_MEMORY_TEST_OWNER_DSN for the provision tests
#   AGENTS_MEMORY_MIGRATE_DSN             - am_migrate DSN (DDL)  -> used by migrate.py
#   AGENTS_MEMORY_DSN                     - am_app DSN (runtime) -> used by the tests
#   AGENTS_MEMORY_TEST_QA_DSN             - loopback QA am_app DSN; the policy plugin
#                                           (tests/_support/agents_memory_policy.py)
#                                           runs DB-backed tests only when it is set
#   AGENTS_MEMORY_REQUIRE_DB=1            - exported here: any DB-gated skip fails the run
#   AM_MIGRATE_PW AM_APP_PW               - throwaway role passwords
#   AM_MAINT_PW AGENTS_MEMORY_MAINT_DSN   - optional: provision am_maint and run the maintenance
#                                           jobs' tests over it (else they use the migrate DSN)
#
# Usage:  bash scripts/ci/run_memory_gates.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
cd "$repo_root"

: "${SUPERUSER_DSN:?set SUPERUSER_DSN (superuser DSN for provisioning)}"
: "${AGENTS_MEMORY_MIGRATE_DSN:?set AGENTS_MEMORY_MIGRATE_DSN (am_migrate)}"
: "${AGENTS_MEMORY_DSN:?set AGENTS_MEMORY_DSN (am_app)}"
: "${AM_MIGRATE_PW:?set AM_MIGRATE_PW}"
: "${AM_APP_PW:?set AM_APP_PW}"
: "${AGENTS_MEMORY_TEST_QA_DSN:?set AGENTS_MEMORY_TEST_QA_DSN (loopback QA am_app DSN)}"
export AGENTS_MEMORY_REQUIRE_DB=1

echo "==> provisioning roles + agents_memory schema (superuser)"
AM_PG_OWNER_DSN="$SUPERUSER_DSN" AM_APP_PASSWORD="$AM_APP_PW" AM_MIGRATE_PASSWORD="$AM_MIGRATE_PW" \
    AM_MAINT_PASSWORD="${AM_MAINT_PW:-}" python -m agents_memory.memory.provision --reset-passwords \
    --database "$(python -c 'import os,sqlalchemy as sa; print(sa.engine.make_url(os.environ["AGENTS_MEMORY_DSN"]).database)')"
export AGENTS_MEMORY_TEST_OWNER_DSN="$SUPERUSER_DSN"
# Test provisioning only (production roles are unchanged): owner-session fixtures switch to
# am_app with SET LOCAL ROLE to exercise RLS policies inside a rolled-back transaction.
python -c 'import os, psycopg; psycopg.connect(os.environ["SUPERUSER_DSN"], autocommit=True).execute("GRANT am_app TO am_migrate")'

echo "==> applying migrations as am_migrate"
python -m agents_memory.memory.migrate

echo "==> running hard-gate tests as am_app (isolation + idempotency + dsn-down)"
# These are the gates T6 must run: agents_memory/memory (repo + server) and
# agents_memory/auth (key auth). DB-backed tests run for real here (DSN is set), so
# a seeded cross-tenant leak makes this command — and the CI job — RED.
python -m pytest -q agents_memory/memory agents_memory/auth tests/test_provision_postgres.py

echo "==> kill-switch rehearsal: roll back 0019, check, re-apply, rerun isolation + catalog"
psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -q -1 -f agents_memory/memory/migrations/rollback/0019_rls_enable.down.sql
rls_on="$(psql "$AGENTS_MEMORY_MIGRATE_DSN" -Atc "select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agents_memory' and c.relrowsecurity")"
[ "$rls_on" = 0 ] || { echo "kill switch left $rls_on tables with row security" >&2; exit 1; }
echo "    rolled back: relrowsecurity tables = 0"
python -m agents_memory.memory.migrate
python -m pytest -q agents_memory/memory/test_rls_isolation.py agents_memory/memory/test_rls_catalog.py
