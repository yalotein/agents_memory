-- Hand-run rollback for 0021 (owner DSN; never applied automatically).
-- Pending rows are copies not yet confirmed in the index; after the rollback rebuild each
-- affected workspace (python -m agents_memory.memory.index_outbox rebuild --workspace <id>)
-- once a build with 0021 is back.
SET LOCAL lock_timeout = '5s';
DROP TABLE IF EXISTS agents_memory.index_outbox;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0021_index_outbox.sql';
