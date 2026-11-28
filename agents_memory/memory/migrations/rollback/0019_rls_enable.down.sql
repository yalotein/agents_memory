-- Kill switch for 0019: disables row-level security on every agents_memory table; rerunnable.
-- With RLS off am_set_context also stops checking membership; the application checks
-- (live principal per request, KeyResolver membership) stay. Run with the owner DSN:
--   psql "$AGENTS_MEMORY_MIGRATE_DSN" -v ON_ERROR_STOP=1 -1 -f agents_memory/memory/migrations/rollback/0019_rls_enable.down.sql
-- Re-enable with: python -m agents_memory.memory.migrate
SET LOCAL lock_timeout = '5s';

DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'agents_memory' AND c.relrowsecurity LOOP
        EXECUTE 'ALTER TABLE agents_memory.' || quote_ident(t) || ' DISABLE ROW LEVEL SECURITY';
    END LOOP;
END $$;

DELETE FROM agents_memory.schema_migrations WHERE filename = '0019_rls_enable.sql';
