-- Hand-run rollback for 0024 (owner DSN; never applied automatically).
-- Roll the platform back to a build before 0024 first: it inserts claim_provenance.claim_id.
SET LOCAL lock_timeout = '5s';
DROP TRIGGER IF EXISTS claim_provenance_claim_id_fill ON agents_memory.claim_provenance;
DROP FUNCTION IF EXISTS agents_memory.claim_provenance_claim_id_fill();
DROP INDEX IF EXISTS agents_memory.claim_provenance_claim_id_idx;
ALTER TABLE agents_memory.claim_provenance DROP COLUMN IF EXISTS claim_id;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0024_claim_id.sql';
