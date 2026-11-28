#!/usr/bin/env bash
# Dump-and-restore drill: the database half of the restore runbook
# (docs/usage/platform-deployment.md, "Database backup and clean-target restore")
# on a throwaway Postgres 16 container, removed on exit.
#
# 1. Source: provision, migrate, custom-format dump, plain-dump fingerprint.
# 2. Make the server fresh: drop the database and the three roles.
# 3. Prove the order matters: pg_restore before the roles exist must fail.
# 4. Runbook order: provision (roles), dropdb, createdb, REVOKE CONNECT FROM PUBLIC,
#    pg_restore --exit-on-error, then provision + migrate as the final `up` does.
# 5. The restored database dumps byte-equal to the source (owners, grants, rows), and
#    PUBLIC cannot connect to it (database ACLs are not in the dump).
#
# Usage: bash scripts/ci/restore_drill.sh
# Env: PY (default <repo>/.venv/bin/python), C (container runtime: `container` on PATH, else `docker`),
#      DRILL_PG_PORT (default 55434). Throwaway credentials only; never real secrets.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"
PY=${PY:-$repo_root/.venv/bin/python}
C=${C:-$(command -v container || command -v docker || echo "$HOME/.codex/apple-container/Payload/bin/container")}
port=${DRILL_PG_PORT:-55434}
name="am-drill-pg-$$"
db=agents_memory

[ -x "$C" ] || { echo "restore drill: needs container or docker at $C (set C)"; exit 1; }
command -v psql >/dev/null || { echo "restore drill: needs psql"; exit 1; }
work=$(mktemp -d)
cleanup() { "$C" stop "$name" >/dev/null 2>&1; "$C" rm "$name" >/dev/null 2>&1; rm -rf "$work"; }
trap cleanup EXIT

"$C" system start >/dev/null 2>&1 || true
"$C" run -d --name "$name" -e POSTGRES_USER=am_admin -e POSTGRES_PASSWORD=drill_admin_pw \
    -e POSTGRES_DB=postgres -p "127.0.0.1:$port:5432" postgres:16 >/dev/null
export AM_PG_OWNER_DSN="postgresql://am_admin:drill_admin_pw@127.0.0.1:$port/postgres"
export AM_APP_PASSWORD=drill_am_app_pw AM_MIGRATE_PASSWORD=drill_am_migrate_pw AM_MAINT_PASSWORD=drill_am_maint_pw
export AGENTS_MEMORY_MIGRATE_DSN="postgresql://am_migrate:$AM_MIGRATE_PASSWORD@127.0.0.1:$port/$db"
for _ in $(seq 60); do psql "$AM_PG_OWNER_DSN" -qtAc 'select 1' >/dev/null 2>&1 && break; sleep 1; done

pg() { "$C" exec "$name" "$@"; }  # pg_dump/pg_restore inside the container, as the runbook does
fingerprint() {  # a plain dump without the per-run \restrict key lines
    pg pg_dump -U am_admin "$db" | grep -Ev '^\\(un)?restrict ' > "$1"
}
provision_and_migrate() {
    "$PY" -m agents_memory.memory.provision --database "$db" >/dev/null && "$PY" -m agents_memory.memory.migrate >/dev/null
}

echo "== source: provision, migrate, dump"
provision_and_migrate
pg pg_dump -U am_admin -Fc -f /tmp/am.dump "$db"
fingerprint "$work/source.sql"
rows=$(psql "$AGENTS_MEMORY_MIGRATE_DSN" -qtAc "select count(*) from agents_memory.schema_migrations")

echo "== fresh server: drop the database and the roles"
pg dropdb -U am_admin "$db"
for role in am_app am_migrate am_maint; do
    pg psql -q -U am_admin -d postgres -c "DROP OWNED BY $role" -c "DROP ROLE $role"
done

echo "== without the roles, pg_restore must fail"
pg createdb -U am_admin "$db"
if pg pg_restore --exit-on-error -U am_admin -d "$db" /tmp/am.dump >/dev/null 2>&1; then
    echo "restore drill: FAIL restore succeeded without the roles"; exit 1
fi
pg dropdb -U am_admin "$db"

echo "== runbook order: provision, dropdb, createdb, revoke, pg_restore, then up (provision + migrate)"
"$PY" -m agents_memory.memory.provision --database "$db" >/dev/null
pg dropdb --maintenance-db=postgres --if-exists -U am_admin "$db"
pg createdb --maintenance-db=postgres -U am_admin --owner=am_admin "$db"
pg psql -q -U am_admin -d postgres -c "REVOKE CONNECT ON DATABASE $db FROM PUBLIC"
pg pg_restore --exit-on-error -U am_admin -d "$db" /tmp/am.dump
provision_and_migrate
fingerprint "$work/restored.sql"

if ! cmp -s "$work/source.sql" "$work/restored.sql"; then
    diff "$work/source.sql" "$work/restored.sql" | head -20
    echo "restore drill: FAIL restored database differs from the source"; exit 1
fi
if [ "$(pg psql -qtA -U am_admin -d postgres -c "select has_database_privilege('public', '$db', 'CONNECT')")" != f ]; then
    echo "restore drill: FAIL PUBLIC can connect to the restored database"; exit 1
fi
echo "restore drill: PASS $rows migrations, restored dump equals the source, PUBLIC cannot connect"
