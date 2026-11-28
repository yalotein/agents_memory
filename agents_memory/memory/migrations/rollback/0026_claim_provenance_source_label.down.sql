-- Hand-run rollback for 0026 (owner DSN; never applied automatically).
-- Roll the platform back to a build before 0026 first: its recall selects the column.
SET LOCAL lock_timeout = '5s';
ALTER TABLE agents_memory.claim_provenance DROP COLUMN IF EXISTS source_label;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0026_claim_provenance_source_label.sql';
