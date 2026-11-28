-- 0022 (rescue Wave 2 row 2.11, design ruling B13): the membership lookup agents-debate's context
-- gate calls. A copy of am_is_member (0018) that returns the role, now, and leaves out archived
-- teams. No GRANT here: AM creates no ad_* role, and `agents-debate provision` grants EXECUTE to
-- ad_migrate (the owner of its gate). Rollback: rollback/0022_debate_tenant.down.sql.
SET LOCAL lock_timeout = '5s';

CREATE OR REPLACE FUNCTION agents_memory.am_member_role(p_tenant text, p_user text) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT m.role FROM agents_memory.memberships m
    JOIN agents_memory.teams t ON t.tenant = m.tenant
    WHERE m.tenant = p_tenant AND m.user_id = p_user AND t.archived_at IS NULL
$$;

REVOKE ALL ON FUNCTION agents_memory.am_member_role(text, text) FROM PUBLIC;
