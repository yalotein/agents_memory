-- Membership lifecycle (IX-DOMA-03): key revoke reason, invite expiry, document
-- retention window and team archive columns. Idempotent: safe to re-apply.
-- No per-table GRANT statements: only columns are added to existing tables.
ALTER TABLE agents_memory.api_keys ADD COLUMN IF NOT EXISTS revoked_reason text;
ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
    OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user'));
-- Historical revoked rows keep NULL: their reason is unknown.

ALTER TABLE agents_memory.team_invites ADD COLUMN IF NOT EXISTS expires_at timestamptz;
UPDATE agents_memory.team_invites SET expires_at = created_at + interval '14 days' WHERE expires_at IS NULL;
ALTER TABLE agents_memory.team_invites ALTER COLUMN expires_at SET DEFAULT now() + interval '14 days',
                                       ALTER COLUMN expires_at SET NOT NULL;

ALTER TABLE agents_memory.team_policies ADD COLUMN IF NOT EXISTS document_retention_days integer;
ALTER TABLE agents_memory.team_policies DROP CONSTRAINT IF EXISTS team_policies_document_days_chk;
ALTER TABLE agents_memory.team_policies ADD CONSTRAINT team_policies_document_days_chk
    CHECK (document_retention_days IS NULL OR document_retention_days > 0);

ALTER TABLE agents_memory.teams ADD COLUMN IF NOT EXISTS archived_at timestamptz,
                                ADD COLUMN IF NOT EXISTS archived_by text;
