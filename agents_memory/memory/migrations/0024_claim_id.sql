-- 0024 (rescue Wave 10 row 10.6, MCQ-12): the claim id is computed in one place. Python
-- (repo_reads.claim_id) fills claim_provenance.claim_id at insert time and get_provenance looks
-- rows up by this column; SQL no longer recomputes the id, whose whitespace and case rules
-- differed from Python's for non-ASCII text (U+00A0, 'É').
-- The SQL backfill below only makes the column NOT NULL-safe: migrate.py then rewrites every
-- existing row's id with Python's claim_id() in the same transaction (SQL cannot match it for
-- U+3000, U+00A0 or non-ASCII case), so a claim recorded before 0024 keeps the id it was given.
-- The trigger fills claim_id for a platform build from before 0024 that still inserts without
-- it (stop or upgrade the platform with 0024; such rows get the SQL id, exact for ASCII).
-- No GRANT: am_app already has DML here.
-- Rollback: rollback/0024_claim_id.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.claim_provenance ADD COLUMN IF NOT EXISTS claim_id text;
UPDATE agents_memory.claim_provenance
   SET claim_id = md5(lower(btrim(regexp_replace(claim, '\s+', ' ', 'g'))))
 WHERE claim_id IS NULL;
ALTER TABLE agents_memory.claim_provenance ALTER COLUMN claim_id SET NOT NULL;
CREATE INDEX IF NOT EXISTS claim_provenance_claim_id_idx
    ON agents_memory.claim_provenance (tenant, investigation_id, claim_id);

CREATE OR REPLACE FUNCTION agents_memory.claim_provenance_claim_id_fill()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.claim_id IS NULL THEN
        NEW.claim_id := md5(lower(btrim(regexp_replace(NEW.claim, '\s+', ' ', 'g'))));
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS claim_provenance_claim_id_fill ON agents_memory.claim_provenance;
CREATE TRIGGER claim_provenance_claim_id_fill
    BEFORE INSERT ON agents_memory.claim_provenance
    FOR EACH ROW EXECUTE FUNCTION agents_memory.claim_provenance_claim_id_fill();
