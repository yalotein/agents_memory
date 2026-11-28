-- Hand-run rollback of 0018 with the owner DSN; rerunnable. Run it only after the application
-- is back on a pre-RLS build and 0019 has been rolled back:
--   psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f agents_memory/memory/migrations/rollback/0018_rls_prepare.down.sql
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'agents_memory' AND c.relrowsecurity) THEN
    RAISE EXCEPTION 'disable RLS first (0019 down)';
  END IF;
END $$;

DO $$
DECLARE p record;
BEGIN
  FOR p IN SELECT policyname, tablename FROM pg_policies
           WHERE schemaname = 'agents_memory' AND left(policyname, 3) = 'am_' LOOP
    EXECUTE 'DROP POLICY IF EXISTS ' || quote_ident(p.policyname) || ' ON agents_memory.' || quote_ident(p.tablename);
  END LOOP;
END $$;

-- 0005 trigger body, verbatim.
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

DROP FUNCTION IF EXISTS agents_memory.am_set_context(text, text);
DROP FUNCTION IF EXISTS agents_memory.am_key_lookup(text);
DROP FUNCTION IF EXISTS agents_memory.am_is_member(text, text);
DROP FUNCTION IF EXISTS agents_memory.am_tenant();
DROP FUNCTION IF EXISTS agents_memory.am_user();

GRANT UPDATE ON agents_memory.api_keys, agents_memory.team_invites, agents_memory.memberships TO am_app;
DROP INDEX IF EXISTS agents_memory.team_invites_invitee_idx;
ALTER TABLE agents_memory.claim_content DROP COLUMN IF EXISTS tenant;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0018_rls_prepare.sql';
