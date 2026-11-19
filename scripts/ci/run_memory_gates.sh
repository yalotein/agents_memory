#!/usr/bin/env bash
# Run the agents_memory hard-gate tests (cross-tenant isolation + idempotency +
# DSN-down) against a Postgres, the SAME way CI does. Used by:
#   * .github/workflows/ci.yml  (memory-gates job, Postgres service container)
#   * a developer locally        (point it at any throwaway Postgres)
#
# It is deliberately self-contained: provision roles+schema, apply migrations as
# am_migrate, then run the gate tests as am_app. The tests themselves wrap every
# write in a transaction that is rolled back, so they never leave rows behind.
#
# Required env (all are throwaway CI-local values, NEVER real secrets):
#   PGHOST PGPORT                         - where the test Postgres listens
#   SUPERUSER_DSN                         - superuser DSN for provisioning
#   AGENTS_MEMORY_MIGRATE_DSN             - am_migrate DSN (DDL)  -> used by migrate.py
#   AGENTS_MEMORY_DSN                     - am_app DSN (runtime) -> used by the tests
#   AGENTS_MEMORY_TEST_QA_DSN             - loopback QA am_app DSN; root conftest.py
#                                           runs DB-backed tests only when it is set
#   AGENTS_MEMORY_REQUIRE_DB=1            - exported here: any DB-gated skip fails the run
#   AM_MIGRATE_PW AM_APP_PW               - throwaway role passwords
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
psql "$SUPERUSER_DSN" \
    -v ON_ERROR_STOP=1 \
    -v am_migrate_pw="$AM_MIGRATE_PW" \
    -v am_app_pw="$AM_APP_PW" \
    -f scripts/ci/provision_test_db.sql

echo "==> applying migrations as am_migrate"
python -m extensions.memory.migrate

echo "==> running hard-gate tests as am_app (isolation + idempotency + dsn-down)"
# These are the gates T6 must run: extensions/memory (repo + server) and
# extensions/auth (key auth). DB-backed tests run for real here (DSN is set), so
# a seeded cross-tenant leak makes this command — and the CI job — RED.
exec python -m pytest -q extensions/memory extensions/auth
