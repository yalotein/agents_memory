-- 0020 (RC-45, MSEC-07): optional key expiry and the password_reset revoke reason.
-- An expired key keeps status 'active' in the row; am_key_lookup reports it as 'expired',
-- so the resolver refuses it like a revoked key. Rollback: rollback/0020_key_expiry.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.api_keys ADD COLUMN IF NOT EXISTS expires_at timestamptz;

ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
    OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user', 'account_disabled',
                          'password_reset'));

CREATE OR REPLACE FUNCTION agents_memory.am_key_lookup(p_key_hash text)
RETURNS TABLE(key_hash text, tenant text, user_id text, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT k.key_hash, k.tenant, k.user_id,
           CASE WHEN k.expires_at <= now() THEN 'expired' ELSE k.status END
    FROM agents_memory.api_keys k WHERE k.key_hash = p_key_hash
$$;
