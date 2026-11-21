-- Hand-run rollback for 0023 (owner DSN; never applied automatically).
-- Drops the saved languages: mail goes back to the request language, else both.
SET LOCAL lock_timeout = '5s';
ALTER TABLE agents_memory.accounts DROP COLUMN IF EXISTS language;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0023_account_language.sql';
