-- Hand-run rollback for 0015 (owner DSN; never applied automatically).
-- Every open gateway session ends: browsers must enter a workspace again.
DROP TABLE IF EXISTS agents_memory.gateway_sessions;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0015_gateway_sessions.sql';
