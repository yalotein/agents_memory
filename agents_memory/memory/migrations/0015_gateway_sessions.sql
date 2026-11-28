-- Gateway sessions (P5-1): the browser cookie's sha256 keys one row; the credential behind it
-- is sealed with a key derived from the cookie itself, so the table alone never yields it.
-- Idempotent: safe to re-apply. No GRANT: ALTER DEFAULT PRIVILEGES gives the app role DML.
CREATE TABLE IF NOT EXISTS agents_memory.gateway_sessions (
    session_hash      text PRIMARY KEY CHECK (session_hash ~ '^[0-9a-f]{64}$'),
    account_id        text NOT NULL,
    account_label     text NOT NULL,  -- email, else user_id
    workspace_id      text NOT NULL,
    workspace_name    text NOT NULL,
    workspace_kind    text NOT NULL CHECK (workspace_kind IN ('personal', 'team')),
    dataset_id        text NULL,
    credential_kind   text NOT NULL CHECK (credential_kind IN ('personal_key', 'session')),
    sealed_credential bytea NOT NULL,  -- nonce || AES-GCM ciphertext
    created_at        timestamptz NOT NULL DEFAULT now(),
    expires_at        timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS gateway_sessions_account_idx
    ON agents_memory.gateway_sessions (account_id, created_at);
CREATE INDEX IF NOT EXISTS gateway_sessions_expires_idx
    ON agents_memory.gateway_sessions (expires_at);
