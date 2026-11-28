-- 0019 (P12-7): enable row-level security on agents_memory (SECU-10). Uses the 0018 policies,
-- context gate and definer lookups. Run as am_migrate, the table owner. No FORCE: the definer
-- functions and the owner DSN (maintenance jobs) rely on owner bypass.
-- Kill switch: rollback/0019_rls_enable.down.sql (disables RLS; see migrations/README.md).
-- No percent signs in this file: migrate.py sends it through psycopg.
SET LOCAL lock_timeout = '5s';

-- 1. Policy preflight: every table outside the exempt set (agents_memory/memory/rls.py
--    RLS_EXEMPT_TABLES) must carry an am_app policy, or enabling RLS would hide all its rows.
DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'agents_memory' AND c.relkind = 'r'
               AND c.relname NOT IN ('schema_migrations', 'gateway_sessions', 'accounts', 'auth_tokens', 'auth_mail_log')
               AND NOT EXISTS (SELECT 1 FROM pg_policies p
                               WHERE p.schemaname = 'agents_memory' AND p.tablename = c.relname
                                 AND 'am_app'::name = ANY(p.roles)) LOOP
        RAISE EXCEPTION USING MESSAGE = 'rls preflight: table ' || t || ' has no am_app policy';
    END LOOP;
END $$;

-- 2. Legacy-key preflight (owner decision 16): a personal key whose tenant is not its user
--    would be refused by am_set_context once RLS is on.
DO $$
DECLARE n bigint;
BEGIN
    SELECT count(*) INTO n FROM agents_memory.api_keys
    WHERE status = 'active' AND tenant <> user_id AND tenant !~ '^team_';
    IF n > 0 THEN
        RAISE EXCEPTION USING MESSAGE = 'rls preflight: ' || n
            || ' active legacy keys; re-mint them first (docs/usage/operations.md)';
    END IF;
END $$;

-- 3. The 0018 claim_content backfill again, for rows an older build wrote after 0018 or
--    behind the kill switch (a NULL tenant would make the row invisible, so forget could not redact it).
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (
            SELECT content_id, tenant FROM agents_memory.claim_provenance WHERE content_id IS NOT NULL
            UNION SELECT content_id, tenant FROM agents_memory.memories WHERE content_id IS NOT NULL
        ) s GROUP BY s.content_id HAVING count(DISTINCT s.tenant) > 1
    ) THEN
        RAISE EXCEPTION '0019: a claim_content row is referenced by more than one tenant; resolve before applying';
    END IF;
END $$;

UPDATE agents_memory.claim_content c SET tenant = s.tenant
FROM (SELECT content_id, tenant FROM agents_memory.claim_provenance WHERE content_id IS NOT NULL
      UNION SELECT content_id, tenant FROM agents_memory.memories WHERE content_id IS NOT NULL) s
WHERE s.content_id = c.id AND c.tenant IS NULL;

-- 4. Enable. gateway_sessions, accounts, auth_tokens and auth_mail_log stay without RLS:
--    sign-in, session-token, link-token and mail-throttle checks run before any workspace context.
DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'agents_memory' AND c.relkind = 'r'
               AND c.relname NOT IN ('schema_migrations', 'gateway_sessions', 'accounts', 'auth_tokens', 'auth_mail_log') LOOP
        EXECUTE 'ALTER TABLE agents_memory.' || quote_ident(t) || ' ENABLE ROW LEVEL SECURITY';
    END LOOP;
END $$;
