-- M6 (2026-09-29): per-team retention policies — team_policies, the table the
-- `am teams retention set|enforce` verbs (agents_memory/memory/retention.py) read
-- and write. Additive only; nothing from 0001-0007 is altered or dropped.
--
-- Run as am_migrate (AGENTS_MEMORY_MIGRATE_DSN). Every object is explicitly
-- schema-qualified to agents_memory. Idempotent: IF NOT EXISTS / OR REPLACE /
-- DROP TRIGGER IF EXISTS, so re-running is a no-op (the 0005/0006 precedent
-- and migrate.py's whole-file exec_driver_sql).
--
-- No per-table GRANT statements: ALTER DEFAULT PRIVILEGES for role am_migrate
-- in schema agents_memory already grants am_app DML on these tables (same
-- note as 0005/0006).

-- ---------------------------------------------------------------------------
-- 1. team_policies — at most one row per team (tenant IS the team id, the
--    0005 shape). The CHECK is the database backstop for a positive retention
--    window; the call site (retention.set_team_retention) raises the
--    structured VALIDATION_ERROR first, so a buggy caller gets a friendly
--    envelope, never a raw IntegrityError. ON DELETE CASCADE: a team's
--    policies die with the team. The retention AUDIT trail in
--    investigation_events is deliberately NOT tied to the team row — the
--    ledger survives the purge by design (structure-only payloads).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.team_policies (
    tenant         text PRIMARY KEY
                   REFERENCES agents_memory.teams(tenant) ON DELETE CASCADE,
    retention_days integer     NOT NULL CHECK (retention_days > 0),
    set_by         text        NOT NULL,          -- owner sub who last set the policy
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 2. updated_at maintenance — reuses the 0002 agents_memory.set_updated_at()
--    trigger function (the memories precedent), so a policy touch bumps
--    updated_at exactly like every other agents_memory table.
-- ---------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_team_policies_updated_at ON agents_memory.team_policies;
CREATE TRIGGER trg_team_policies_updated_at
    BEFORE UPDATE ON agents_memory.team_policies
    FOR EACH ROW
    EXECUTE FUNCTION agents_memory.set_updated_at();
