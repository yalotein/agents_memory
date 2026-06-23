-- CI-only provisioning for the agents_memory gate tests.
--
-- This reproduces, in a THROWAWAY CI Postgres, the exact role/schema posture the
-- live Pigsty Supabase foundation already has (provisioned out-of-band with
-- `pig`):
--
--   * am_migrate — DDL owner of the agents_memory schema (runs migrations).
--   * am_app     — runtime DML role; search_path pinned to agents_memory;
--                  REVOKEd from public; can ONLY touch the agents_memory schema.
--   * schema agents_memory — never `public`.
--   * ALTER DEFAULT PRIVILEGES so tables am_migrate creates are automatically
--     INSERT/SELECT/UPDATE/DELETE-able by am_app (matches the verified-live grant
--     in migrations/0001_initial.sql's header).
--
-- It is NOT used against the live database — only the ephemeral CI service
-- container, whose superuser runs this once before migrations. Passwords here are
-- CI-local throwaways injected by the workflow; they are never real secrets.
--
-- Run as the CI Postgres superuser, e.g.:
--   psql "$SUPERUSER_DSN" -v am_migrate_pw="$PW" -v am_app_pw="$PW" \
--        -f scripts/ci/provision_test_db.sql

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
