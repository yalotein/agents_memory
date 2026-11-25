-- Hand-run rollback for 0025 (owner DSN; never applied automatically).
-- Drops every key's shape and last use. Stop or roll the platform back first: a build from
-- 0025 on stamps last_used_at on every request that presents a key, and would fail without
-- the column.
SET LOCAL lock_timeout = '5s';
ALTER TABLE agents_memory.api_keys DROP COLUMN IF EXISTS key_prefix;
ALTER TABLE agents_memory.api_keys DROP COLUMN IF EXISTS key_last4;
ALTER TABLE agents_memory.api_keys DROP COLUMN IF EXISTS last_used_at;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0025_key_shape.sql';
