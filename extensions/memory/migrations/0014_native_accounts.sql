-- Native accounts (P3-10, owner decisions 7 and 21): email + scrypt password hash,
-- one-time auth tokens and session tokens (sha256 only), and the mail rate-limit log.
-- Every pre-0014 member and key holder becomes a pending account with no email.
-- Idempotent: safe to re-apply. No GRANT: ALTER DEFAULT PRIVILEGES gives the app role DML.
CREATE TABLE IF NOT EXISTS agents_memory.accounts (
    user_id         text PRIMARY KEY CHECK (user_id <> ''),
    email           text UNIQUE NULL,  -- stored normalized (NFC + casefold); NULL only for backfilled rows
    password_hash   text NULL,
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('active', 'pending', 'disabled')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    password_set_at timestamptz NULL,
    CONSTRAINT accounts_active_has_login_chk
        CHECK (status <> 'active' OR (email IS NOT NULL AND password_hash IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS agents_memory.auth_tokens (
    token_hash  text PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id     text NOT NULL REFERENCES agents_memory.accounts (user_id) ON DELETE CASCADE,
    purpose     text NOT NULL CHECK (purpose IN ('invite', 'reset', 'magic', 'session')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    consumed_at timestamptz NULL  -- one-time tokens: consumed; sessions: revoked
);
CREATE INDEX IF NOT EXISTS auth_tokens_user_open_idx
    ON agents_memory.auth_tokens (user_id, purpose) WHERE consumed_at IS NULL;
CREATE INDEX IF NOT EXISTS auth_tokens_expires_idx ON agents_memory.auth_tokens (expires_at);

CREATE TABLE IF NOT EXISTS agents_memory.auth_mail_log (
    email_norm text NOT NULL,
    ip         inet NULL,
    purpose    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS auth_mail_log_email_idx ON agents_memory.auth_mail_log (email_norm, created_at);
CREATE INDEX IF NOT EXISTS auth_mail_log_ip_idx ON agents_memory.auth_mail_log (ip, created_at);

INSERT INTO agents_memory.accounts (user_id)
SELECT user_id FROM agents_memory.memberships WHERE user_id <> ''
UNION
SELECT user_id FROM agents_memory.api_keys WHERE user_id <> ''
ON CONFLICT (user_id) DO NOTHING;

ALTER TABLE agents_memory.api_keys DROP CONSTRAINT IF EXISTS api_keys_revoked_reason_chk;
ALTER TABLE agents_memory.api_keys ADD CONSTRAINT api_keys_revoked_reason_chk CHECK (revoked_reason IS NULL
    OR revoked_reason IN ('membership_removed', 'rotated', 'team_deleted', 'user', 'account_disabled'));
