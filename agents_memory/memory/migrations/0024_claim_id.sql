-- 0024 (rescue Wave 10 row 10.6, MCQ-12): the claim id is computed in one place. Python
-- (repo_reads.claim_id) fills claim_provenance.claim_id at insert time and get_provenance looks
-- rows up by this column; SQL no longer recomputes the id, whose whitespace and case rules
-- differed from Python's for non-ASCII text (U+00A0, 'É').
-- The backfill below uses the old SQL formula, so a row recorded before 0024 keeps the id SQL
-- matched it under (equal to Python's for ASCII claims). No GRANT: am_app already has DML here.
-- Rollback: rollback/0024_claim_id.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.claim_provenance ADD COLUMN IF NOT EXISTS claim_id text;
UPDATE agents_memory.claim_provenance
   SET claim_id = md5(lower(btrim(regexp_replace(claim, '\s+', ' ', 'g'))))
 WHERE claim_id IS NULL;
ALTER TABLE agents_memory.claim_provenance ALTER COLUMN claim_id SET NOT NULL;
CREATE INDEX IF NOT EXISTS claim_provenance_claim_id_idx
    ON agents_memory.claim_provenance (tenant, investigation_id, claim_id);
