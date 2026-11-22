-- Hand-run rollback for 0020 (owner DSN; never applied automatically).
-- Refuses while any key has an expiry (dropping the column would bring an expired key back)
-- or was revoked as 'password_reset' (the older check cannot hold that reason). Revoke or
-- re-mint those keys first.
SET LOCAL lock_timeout = '5s';
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM agents_memory.api_keys WHERE expires_at IS NOT NULL AND status = 'active') THEN
        RAISE EXCEPTION '0020 rollback refused: active keys with an expiry exist';
    END IF;
    IF EXISTS (SELECT 1 FROM agents_memory.api_keys WHERE revoked_reason = 'password_reset') THEN
        RAISE EXCEPTION '0020 rollback refused: keys revoked as password_reset exist';
    END IF;
END $$;
CREATE OR REPLACE FUNCTION agents_memory.am_key_lookup(p_key_hash text)
RETURNS TABLE(key_hash text, tenant text, user_id text, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT k.key_hash, k.tenant, k.user_id, k.status
    FROM agents_memory.api_keys k WHERE k.key_hash = p_key_hash
$$;
ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
    OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user', 'account_disabled'));
ALTER TABLE agents_memory.api_keys DROP COLUMN IF EXISTS expires_at;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0020_key_expiry.sql';
