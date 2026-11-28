-- 0018 (P12-1): row-level security preparation. INERT for the running build: policies are
-- created but no table has ROW LEVEL SECURITY enabled (0019 enables it; rolling 0019 back is
-- the kill switch). Run as am_migrate, which owns the definer functions below.
-- Idempotent: CREATE OR REPLACE, IF NOT EXISTS, DROP POLICY IF EXISTS + CREATE POLICY.
-- Rollback: rollback/0018_rls_prepare.down.sql (only after 0019 is rolled back).
SET LOCAL lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 1. Transaction-local context readers. '' (unset) reads as NULL, which matches nothing.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.am_tenant() RETURNS text
LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('am.tenant', true), '') $$;

CREATE OR REPLACE FUNCTION agents_memory.am_user() RETURNS text
LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('am.user', true), '') $$;

-- ---------------------------------------------------------------------------
-- 2. Definer lookups for checks made before a workspace context exists. Narrow: fixed
--    search_path, schema-qualified bodies, executable by am_app only.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.am_is_member(p_tenant text, p_user text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (SELECT 1 FROM agents_memory.memberships m
                   WHERE m.tenant = p_tenant AND m.user_id = p_user)
$$;

CREATE OR REPLACE FUNCTION agents_memory.am_key_lookup(p_key_hash text)
RETURNS TABLE(key_hash text, tenant text, user_id text, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT k.key_hash, k.tenant, k.user_id, k.status
    FROM agents_memory.api_keys k WHERE k.key_hash = p_key_hash
$$;

REVOKE ALL ON FUNCTION agents_memory.am_is_member(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION agents_memory.am_key_lookup(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agents_memory.am_is_member(text, text) TO am_app;
GRANT EXECUTE ON FUNCTION agents_memory.am_key_lookup(text) TO am_app;

-- ---------------------------------------------------------------------------
-- 3. Context gate (invoker). The membership check runs only while RLS is active for the
--    caller, so it arrives with 0019 and leaves with the kill switch.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.am_set_context(p_tenant text, p_user text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF row_security_active('agents_memory.memories') AND p_tenant IS NOT NULL AND (
         (p_tenant ~ '^team_' AND NOT agents_memory.am_is_member(p_tenant, p_user))
      OR (p_tenant !~ '^team_' AND p_tenant IS DISTINCT FROM p_user)) THEN
        RAISE EXCEPTION 'no memory scope for this identity' USING ERRCODE = '42501';
    END IF;
    PERFORM set_config('am.tenant', coalesce(p_tenant, ''), true),
            set_config('am.user', coalesce(p_user, ''), true);
END $$;

REVOKE ALL ON FUNCTION agents_memory.am_set_context(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agents_memory.am_set_context(text, text) TO am_app;

-- ---------------------------------------------------------------------------
-- 4. 0005's shared-scope trigger, with the memberships read moved behind the definer lookup
--    (under RLS am_app may not see the membership row). Same message for both arms.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION agents_memory.api_keys_shared_scope_check()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.tenant ~ '^team_' THEN
        IF NOT agents_memory.am_is_member(NEW.tenant, NEW.user_id) THEN
            RAISE EXCEPTION 'shared-scope key rejected';
        END IF;
    ELSIF NEW.tenant <> NEW.user_id THEN
        RAISE EXCEPTION 'shared-scope key rejected';
    END IF;
    RETURN NEW;
END $$;

-- ---------------------------------------------------------------------------
-- 5. claim_content gets its owning tenant (no DEFAULT; 0019 repeats the backfill).
-- ---------------------------------------------------------------------------
ALTER TABLE agents_memory.claim_content ADD COLUMN IF NOT EXISTS tenant text;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (
            SELECT content_id, tenant FROM agents_memory.claim_provenance WHERE content_id IS NOT NULL
            UNION SELECT content_id, tenant FROM agents_memory.memories WHERE content_id IS NOT NULL
        ) s GROUP BY s.content_id HAVING count(DISTINCT s.tenant) > 1
    ) THEN
        RAISE EXCEPTION '0018: a claim_content row is referenced by more than one tenant; resolve before applying';
    END IF;
END $$;

UPDATE agents_memory.claim_content c SET tenant = s.tenant
FROM (SELECT content_id, tenant FROM agents_memory.claim_provenance WHERE content_id IS NOT NULL
      UNION SELECT content_id, tenant FROM agents_memory.memories WHERE content_id IS NOT NULL) s
WHERE s.content_id = c.id AND c.tenant IS NULL;

-- ---------------------------------------------------------------------------
-- 6. The invitee read policy filters on invitee_sub.
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS team_invites_invitee_idx ON agents_memory.team_invites (invitee_sub);

-- ---------------------------------------------------------------------------
-- 7. Column grants: am_app may update only the lifecycle columns of these tables.
-- ---------------------------------------------------------------------------
REVOKE UPDATE ON agents_memory.api_keys, agents_memory.team_invites, agents_memory.memberships FROM am_app;
GRANT UPDATE (status, revoked_at, revoked_reason) ON agents_memory.api_keys TO am_app;
GRANT UPDATE (status, responded_at) ON agents_memory.team_invites TO am_app;
GRANT UPDATE (role) ON agents_memory.memberships TO am_app;

-- ---------------------------------------------------------------------------
-- 8. Policies for am_app (created, not enabled). Helpers are wrapped in (SELECT ...) so they
--    are evaluated once per statement. Permissive policies OR together per command.
--    Exempt (agents_memory/memory/rls.py RLS_EXEMPT_TABLES): schema_migrations, gateway_sessions,
--    accounts, auth_tokens, auth_mail_log.
-- ---------------------------------------------------------------------------
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['investigation_events', 'findings', 'ruled_out', 'sources',
        'claim_provenance', 'claim_content', 'memories', 'document_annotations',
        'prompt_templates', 'team_policies', 'membership_events'] LOOP
        -- quote_ident, not format(): migrate.py sends the file through psycopg, which treats percent signs as placeholders.
        EXECUTE 'DROP POLICY IF EXISTS am_tenant_rw ON agents_memory.' || quote_ident(t);
        EXECUTE 'CREATE POLICY am_tenant_rw ON agents_memory.' || quote_ident(t) || ' FOR ALL TO am_app'
            ' USING (tenant = (SELECT agents_memory.am_tenant()))'
            ' WITH CHECK (tenant = (SELECT agents_memory.am_tenant()))';
    END LOOP;
END $$;

DROP POLICY IF EXISTS am_members_write ON agents_memory.memberships;
CREATE POLICY am_members_write ON agents_memory.memberships FOR ALL TO am_app
    USING (tenant = (SELECT agents_memory.am_tenant()))
    WITH CHECK (tenant = (SELECT agents_memory.am_tenant()));
DROP POLICY IF EXISTS am_members_read ON agents_memory.memberships;
CREATE POLICY am_members_read ON agents_memory.memberships FOR SELECT TO am_app
    USING (user_id = (SELECT agents_memory.am_user()));

DROP POLICY IF EXISTS am_teams_write ON agents_memory.teams;
CREATE POLICY am_teams_write ON agents_memory.teams FOR ALL TO am_app
    USING (tenant = (SELECT agents_memory.am_tenant()))
    WITH CHECK (tenant = (SELECT agents_memory.am_tenant()));
DROP POLICY IF EXISTS am_teams_read ON agents_memory.teams;
CREATE POLICY am_teams_read ON agents_memory.teams FOR SELECT TO am_app
    USING (EXISTS (SELECT 1 FROM agents_memory.memberships m
                   WHERE m.tenant = teams.tenant AND m.user_id = (SELECT agents_memory.am_user()))
        OR EXISTS (SELECT 1 FROM agents_memory.team_invites i
                   WHERE i.tenant = teams.tenant AND i.invitee_sub = (SELECT agents_memory.am_user())
                     AND i.status = 'pending'));

DROP POLICY IF EXISTS am_invites_write ON agents_memory.team_invites;
CREATE POLICY am_invites_write ON agents_memory.team_invites FOR ALL TO am_app
    USING (tenant = (SELECT agents_memory.am_tenant()))
    WITH CHECK (tenant = (SELECT agents_memory.am_tenant()));
DROP POLICY IF EXISTS am_invites_invitee_read ON agents_memory.team_invites;
CREATE POLICY am_invites_invitee_read ON agents_memory.team_invites FOR SELECT TO am_app
    USING (invitee_sub = (SELECT agents_memory.am_user()));
DROP POLICY IF EXISTS am_invites_invitee_update ON agents_memory.team_invites;
CREATE POLICY am_invites_invitee_update ON agents_memory.team_invites FOR UPDATE TO am_app
    USING (invitee_sub = (SELECT agents_memory.am_user()))
    WITH CHECK (invitee_sub = (SELECT agents_memory.am_user()));

DROP POLICY IF EXISTS am_keys_rw ON agents_memory.api_keys;
CREATE POLICY am_keys_rw ON agents_memory.api_keys FOR ALL TO am_app
    USING (tenant = (SELECT agents_memory.am_tenant()) OR user_id = (SELECT agents_memory.am_user())
           OR sub = (SELECT agents_memory.am_user()))
    WITH CHECK (tenant = (SELECT agents_memory.am_tenant()) OR user_id = (SELECT agents_memory.am_user())
                OR sub = (SELECT agents_memory.am_user()));

DROP POLICY IF EXISTS am_scope_datasets_rw ON agents_memory.scope_datasets;
CREATE POLICY am_scope_datasets_rw ON agents_memory.scope_datasets FOR ALL TO am_app
    USING (workspace_id = (SELECT agents_memory.am_tenant()))
    WITH CHECK (workspace_id = (SELECT agents_memory.am_tenant()));

-- ragflow_tenants keeps P10-2's missing DELETE grant for am_app; the policy does not add one.
DROP POLICY IF EXISTS am_scope_rw ON agents_memory.ragflow_tenants;
CREATE POLICY am_scope_rw ON agents_memory.ragflow_tenants FOR ALL TO am_app
    USING (scope_id = (SELECT agents_memory.am_tenant()))
    WITH CHECK (scope_id = (SELECT agents_memory.am_tenant()));
DROP POLICY IF EXISTS am_scope_rw ON agents_memory.ragflow_migration_items;
CREATE POLICY am_scope_rw ON agents_memory.ragflow_migration_items FOR ALL TO am_app
    USING (scope_id = (SELECT agents_memory.am_tenant()))
    WITH CHECK (scope_id = (SELECT agents_memory.am_tenant()));
