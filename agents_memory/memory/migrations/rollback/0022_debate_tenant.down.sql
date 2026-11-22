-- Hand-run rollback for 0022 (owner DSN; never applied automatically).
-- Roll agents-debate's tenant gate back first: its ad_set_context calls this function.
SET LOCAL lock_timeout = '5s';
DROP FUNCTION IF EXISTS agents_memory.am_member_role(text, text);
DELETE FROM agents_memory.schema_migrations WHERE filename = '0022_debate_tenant.sql';
