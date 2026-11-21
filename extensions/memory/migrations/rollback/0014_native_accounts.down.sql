-- Hand-run rollback for 0014 (owner DSN; never applied automatically).
-- Refuses while any account has a password (dropping it would lock every person out)
-- or any key was revoked as 'account_disabled' (0013's check cannot hold that reason).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM agents_memory.accounts WHERE password_hash IS NOT NULL) THEN
        RAISE EXCEPTION '0014 rollback refused: accounts with passwords exist';
    END IF;
    IF EXISTS (SELECT 1 FROM agents_memory.api_keys WHERE revoked_reason = 'account_disabled') THEN
        RAISE EXCEPTION '0014 rollback refused: keys revoked as account_disabled exist';
    END IF;
END $$;
DROP TABLE IF EXISTS agents_memory.auth_mail_log;
DROP TABLE IF EXISTS agents_memory.auth_tokens;
DROP TABLE IF EXISTS agents_memory.accounts;
ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
    OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user'));
DELETE FROM agents_memory.schema_migrations WHERE filename = '0014_native_accounts.sql';
