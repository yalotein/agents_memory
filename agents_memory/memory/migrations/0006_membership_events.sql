-- M1 follow-up: membership audit trail — membership_events + the trigger that
-- is its ONLY writer. Additive only; nothing from 0001-0005 is altered or
-- dropped.
--
-- Run as am_migrate (AGENTS_MEMORY_MIGRATE_DSN). Every object is explicitly
-- schema-qualified to agents_memory. Idempotent: IF NOT EXISTS / OR REPLACE /
-- DROP TRIGGER IF EXISTS, so re-running is a no-op (matches the 0005
-- precedent and migrate.py's whole-file exec_driver_sql).
--
-- Actor contract: mutating callers (teams.py) stamp the bind-parameter-safe
-- GUC via SELECT set_config('am.actor_sub', :actor, true) on the same
-- connection before the mutation (is_local=true is the SET LOCAL equivalent
-- that accepts bind params; a plain `SET LOCAL ... = :param` does not).
-- Out-of-band SQL (psql, other tools) leaves the GUC unset: INSERT then falls
-- back to the membership's created_by, UPDATE/DELETE record actor_sub NULL.
-- teams.py NEVER inserts into membership_events directly — the trigger is the
-- single writer, so exactly one audit row per mutation holds by construction.
--
-- Defined-but-empty quirk: once set_config assigns a custom GUC on a session,
-- the placeholder survives the end of that transaction, and LATER
-- transactions on the same (pooled) session read '' — defined-but-empty —
-- from current_setting(name, true), not NULL. Every read below is therefore
-- wrapped in NULLIF(..., '') so '' is treated exactly like NULL; without it,
-- a pooled session that ever served a stamped verb would record actor_sub ''
-- for out-of-band mutations and suppress the INSERT's created_by fallback.
--
-- No per-table GRANT statements: ALTER DEFAULT PRIVILEGES for role am_migrate
-- in schema agents_memory already grants am_app DML on tables it creates
-- (same note as 0005), which is why the trigger's INSERT into
-- membership_events works when am_app mutates memberships.

-- ---------------------------------------------------------------------------
-- 1. membership_events — the audit trail. One row per membership mutation.
--    Deliberately NO foreign key to memberships: the trail must survive the
--    audited row's deletion (a revoke event outlives the revoked row).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.membership_events (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant      text NOT NULL,                -- the team id (memberships.tenant)
    subject_sub text NOT NULL,                -- the membership's user_id
    actor_sub   text,                         -- who acted; NULL = out-of-band
    action      text NOT NULL CHECK (action IN ('grant', 'revoke', 'role_change')),
    role        text,                         -- the resulting (grant/role_change) or
                                              -- former (revoke: role = old_role) role
    old_role    text,                         -- role before a role_change/revoke
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS membership_events_tenant_created_idx
    ON agents_memory.membership_events (tenant, created_at);

-- ---------------------------------------------------------------------------
-- 2. The audit trigger — AFTER INSERT OR UPDATE OF role OR DELETE, FOR EACH
--    ROW. UPDATE OF role only: created_by/created_at are immutable by
--    convention (teams.py never issues bare updates), so role is the only
--    column whose change is a membership event.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.membership_events_write()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO agents_memory.membership_events
            (tenant, subject_sub, actor_sub, action, role)
        VALUES (
            NEW.tenant,
            NEW.user_id,
            COALESCE(NULLIF(current_setting('am.actor_sub', true), ''), NEW.created_by),
            'grant',
            NEW.role
        );
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO agents_memory.membership_events
            (tenant, subject_sub, actor_sub, action, role, old_role)
        VALUES (
            NEW.tenant,
            NEW.user_id,
            NULLIF(current_setting('am.actor_sub', true), ''),
            'role_change',
            NEW.role,
            OLD.role
        );
        RETURN NEW;
    ELSE
        INSERT INTO agents_memory.membership_events
            (tenant, subject_sub, actor_sub, action, role, old_role)
        VALUES (
            OLD.tenant,
            OLD.user_id,
            NULLIF(current_setting('am.actor_sub', true), ''),
            'revoke',
            OLD.role,
            OLD.role
        );
        RETURN OLD;
    END IF;
END $$;

DROP TRIGGER IF EXISTS memberships_audit ON agents_memory.memberships;
CREATE TRIGGER memberships_audit
    AFTER INSERT OR UPDATE OF role OR DELETE ON agents_memory.memberships
    FOR EACH ROW EXECUTE FUNCTION agents_memory.membership_events_write();
