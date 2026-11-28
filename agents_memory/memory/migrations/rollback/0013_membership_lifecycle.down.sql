-- Hand-run rollback for 0013 (owner DSN; never applied automatically).
-- Refuses while any team is archived: dropping archived_at would bring an archived
-- team back to life. Revoke reasons, invite expiry and document windows are lost.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM agents_memory.teams WHERE archived_at IS NOT NULL) THEN
        RAISE EXCEPTION '0013 rollback refused: archived teams exist; purge or unarchive them first';
    END IF;
END $$;
ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk,
                                   DROP COLUMN IF EXISTS revoked_reason;
ALTER TABLE agents_memory.team_invites DROP COLUMN IF EXISTS expires_at;
ALTER TABLE agents_memory.team_policies DROP CONSTRAINT IF EXISTS team_policies_document_days_chk,
                                        DROP COLUMN IF EXISTS document_retention_days;
ALTER TABLE agents_memory.teams DROP COLUMN IF EXISTS archived_at,
                                DROP COLUMN IF EXISTS archived_by;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0013_membership_lifecycle.sql';
