-- Operator-grade provisioning of the agents_memory schema + roles on a REAL Postgres.
--
-- WHAT THIS DOES (idempotent — safe to re-run; it only re-asserts posture):
--   * am_migrate — DDL owner of the agents_memory schema (runs migrations).
--   * am_app     — runtime DML role; search_path pinned to agents_memory;
--                  REVOKEd from public; can ONLY touch the agents_memory schema.
--   * schema agents_memory — never `public`.
--   * ALTER DEFAULT PRIVILEGES so tables am_migrate creates are automatically
--     INSERT/SELECT/UPDATE/DELETE-able by am_app (matches the verified-live grant
--     in extensions/memory/migrations/0001_initial.sql's header).
--   * CREATE EXTENSION pgcrypto (gen_random_uuid(), used by DDL defaults).
--
-- WHAT THIS DOES NOT DO: create any tables (migrations own all DDL — run
-- `python -m extensions.memory.migrate` as am_migrate afterwards), touch data,
-- or create databases. It assumes the target database already exists.
--
-- WHEN TO RUN: once per environment, BEFORE the first migrate, against a fresh
-- Postgres (self-hosted Supabase, Pigsty, or plain Postgres; target verified on
-- 18.x). The live Pigsty foundation was originally provisioned out-of-band with
-- `pig`; this script reproduces that exact posture for any environment in a
-- reviewable, re-runnable form.
--
-- PREREQUISITES: psql connected as a superuser (or a role with CREATEROLE,
-- CREATE SCHEMA, and CREATE EXTENSION rights — e.g. the Supabase `postgres`
-- user). Supply BOTH role passwords as psql variables — prefer generated
-- secrets (`./scripts/gen_secrets.sh`) over hand-picked ones:
--
--   psql "$SUPERUSER_DSN" -v ON_ERROR_STOP=1 \
--        -v am_migrate_pw="$(openssl rand -hex 24)" \
--        -v am_app_pw="$(openssl rand -hex 24)" \
--        -f scripts/provision_schema.sql
--
-- then point the migrate/runtime DSNs at the new roles, e.g.:
--   AGENTS_MEMORY_MIGRATE_DSN=postgresql://am_migrate:<pw>@<host>/<db>
--   AGENTS_MEMORY_DSN=postgresql://am_app:<pw>@<host>/<db>
--
-- CI TWIN: scripts/ci/provision_test_db.sql is the CI-local variant of this
-- script (same posture, throwaway passwords injected by the workflow). The two
-- must stay in sync — change both together.
--
-- Run as the superuser, e.g.:
--   psql "$SUPERUSER_DSN" -v ON_ERROR_STOP=1 \
--        -v am_migrate_pw="$AM_MIGRATE_PW" -v am_app_pw="$AM_APP_PW" \
--        -f scripts/provision_schema.sql

\set ON_ERROR_STOP on

-- pgcrypto provides gen_random_uuid(), used by the DDL defaults.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Roles. LOGIN so both can connect over TCP (scram in prod; md5/trust in CI).
-- psql :'var' interpolation does NOT reach inside a DO $$...$$ block (the body is
-- an opaque string to psql), so handle the conditional CREATE with a guard query
-- that emits the CREATE only when the role is absent, then \gexec it. Re-running
-- is a no-op (idempotent), and ALTER ROLE ... PASSWORD below resets the password
-- either way so a re-provision always lands the expected credentials.
SELECT 'CREATE ROLE am_migrate LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'am_migrate')
\gexec
SELECT 'CREATE ROLE am_app LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'am_app')
\gexec
ALTER ROLE am_migrate LOGIN PASSWORD :'am_migrate_pw';
ALTER ROLE am_app LOGIN PASSWORD :'am_app_pw';

-- The schema this service owns. am_migrate is the owner (DDL authority).
CREATE SCHEMA IF NOT EXISTS agents_memory AUTHORIZATION am_migrate;

-- am_app pins search_path to agents_memory (defence in depth — repo.py also pins
-- it per-connection and schema-qualifies every statement).
ALTER ROLE am_app SET search_path = agents_memory;

-- am_app must be able to enter the schema, but NOT create objects in it.
GRANT USAGE ON SCHEMA agents_memory TO am_app;

-- Lock the runtime role out of public so a missing schema-qualification can never
-- silently land a table in public (mirrors the live "REVOKEd from public" posture).
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM am_app;

-- Tables/sequences am_migrate creates in agents_memory are automatically usable
-- (DML only) by am_app — so the migration needs no per-table GRANT.
ALTER DEFAULT PRIVILEGES FOR ROLE am_migrate IN SCHEMA agents_memory
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO am_app;
ALTER DEFAULT PRIVILEGES FOR ROLE am_migrate IN SCHEMA agents_memory
    GRANT SELECT, USAGE ON SEQUENCES TO am_app;
