-- Phase 6 (M1, stream A): team shared memory — teams + membership, and the
-- mint-time grant enforcement. Additive only; nothing from 0001-0004 is
-- altered or dropped.
--
-- Run as am_migrate (AGENTS_MEMORY_MIGRATE_DSN). Every object is explicitly
-- schema-qualified to agents_memory. Idempotent: IF NOT EXISTS / OR REPLACE /
-- DROP TRIGGER IF EXISTS, so re-running is a no-op (matches the 0002 plpgsql
-- precedent and migrate.py's whole-file exec_driver_sql).
--
-- No per-table GRANT statements: ALTER DEFAULT PRIVILEGES for role am_migrate
-- in schema agents_memory already grants am_app DML on these tables
-- (scripts/ci/provision_test_db.sql:60-63 reproduces the verified-live grant),
-- which is also why the trigger function's SELECT on memberships works when
-- am_app inserts keys.

-- ---------------------------------------------------------------------------
-- 1. teams — one row per team; `tenant` IS the team's scope id.
--    Strict shape (regex, not LIKE/ESCAPE — GUC-independent under
--    standard_conforming_strings=on): 'team_<uuid4 hex>', lowercase. The shape
--    keeps team ids non-colliding with GoTrue subs, unguessable, and
--    self-describing.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.teams (
    tenant       text PRIMARY KEY,             -- 'team_<uuid4 hex>'; the team scope id
    display_name text,
    created_by   text NOT NULL,                -- creator's sub
    created_at   timestamptz NOT NULL DEFAULT now(),
    -- GUC-independent strict shape (regex, not LIKE/ESCAPE):
    CONSTRAINT teams_tenant_format CHECK (tenant ~ '^team_[0-9a-f]{32}$')
);

-- ---------------------------------------------------------------------------
-- 2. memberships — the grant. (tenant, user_id) PK; role gates the owner
--    override escalation (design §4.6). Deleting the row revokes immediately
--    (request-time enforcement, design §4.4).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.memberships (
    tenant      text NOT NULL REFERENCES agents_memory.teams(tenant) ON DELETE CASCADE,
    user_id     text NOT NULL,                 -- member's sub (GoTrue id)
    role        text NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'member')),
    created_by  text NOT NULL,                 -- who granted the membership
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, user_id)
);
CREATE INDEX IF NOT EXISTS memberships_user_idx ON agents_memory.memberships (user_id);

-- ---------------------------------------------------------------------------
-- 3. Shared-scope grant enforcement on api_keys, mint-time AND re-scope-time:
--    * any api_keys row whose tenant is team-shaped requires a membership row
--      for (tenant, user_id) — REGARDLESS of whether tenant = user_id, so a
--      buggy route cannot smuggle a "personal" identity into a team tenant;
--    * any other tenant <> user_id row is rejected outright.
--    INSERT *or* UPDATE OF (tenant, user_id): am_app holds UPDATE on api_keys
--    (revoke path), so an INSERT-only trigger would be bypassable with the
--    application DSN.
--
--    Both failure arms raise the SAME generic message: if a route ever
--    surfaces the DB error, "no such team" must be indistinguishable from
--    "team exists, you are not in it" (T2 team-existence oracle).
--
--    The trigger checks the looser '^team_' prefix deliberately: any
--    team-LOOKING tenant demands a membership, and only well-formed team ids
--    can exist in teams (the membership FK target), so the strict shape is
--    still enforced end-to-end.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.api_keys_shared_scope_check()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.tenant ~ '^team_' THEN
        IF NOT EXISTS (
            SELECT 1 FROM agents_memory.memberships
            WHERE tenant = NEW.tenant AND user_id = NEW.user_id
        ) THEN
            RAISE EXCEPTION 'shared-scope key rejected';
        END IF;
    ELSIF NEW.tenant <> NEW.user_id THEN
        RAISE EXCEPTION 'shared-scope key rejected';
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS api_keys_shared_scope_check ON agents_memory.api_keys;
CREATE TRIGGER api_keys_shared_scope_check
    BEFORE INSERT OR UPDATE OF tenant, user_id ON agents_memory.api_keys
    FOR EACH ROW EXECUTE FUNCTION agents_memory.api_keys_shared_scope_check();
