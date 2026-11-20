-- Per-workspace RAGFlow tenants (P10-2): one row per personal or team workspace, holding the
-- tenant's login email, user id and its API token sealed by token_vault.TokenVault
-- ('<kid>:<b64(nonce||ct)>', AAD = scope_id). Migration items track the resumable document,
-- chat and search copy from the shared tenant. Idempotent: safe to re-apply.
CREATE TABLE IF NOT EXISTS agents_memory.ragflow_tenants (
    scope_id          text PRIMARY KEY CHECK (length(scope_id) BETWEEN 1 AND 300),
    ragflow_email     text NOT NULL UNIQUE CHECK (ragflow_email ~ '^am-[0-9a-f]{32}@agents-memory\.invalid$'),
    ragflow_user_id   text UNIQUE,
    token_sealed      text,
    model_profile_sha text,
    status            text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','ready','migrating','active','retiring','retired','failed')),
    last_error        text CHECK (length(last_error) <= 2000),
    attempts          integer NOT NULL DEFAULT 0,
    status_changed_at timestamptz NOT NULL DEFAULT now(),
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ragflow_tenants_status_idx
    ON agents_memory.ragflow_tenants (status, status_changed_at);

CREATE TABLE IF NOT EXISTS agents_memory.ragflow_migration_items (
    scope_id   text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('dataset','document','chat','search','chat_history')),
    source_id  text NOT NULL,
    target_id  text,
    pass       smallint NOT NULL DEFAULT 1 CHECK (pass IN (1,2)),
    status     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','copied','skipped','failed','deleted')),
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (scope_id, kind, source_id)
);

-- Default privileges grant am_app full DML (0001); tenant rows are retired, never deleted by the app.
REVOKE DELETE ON agents_memory.ragflow_tenants FROM am_app;
