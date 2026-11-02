-- Reusable, identity-scoped prompt templates (R30).
-- Team rows cascade with the team; personal rows are keyed to their owner.
CREATE TABLE IF NOT EXISTS agents_memory.prompt_templates (
    id             uuid PRIMARY KEY,
    tenant         text NOT NULL,
    owner_user_id  text NOT NULL,
    scope          text NOT NULL CHECK (scope IN ('personal', 'team')),
    team_tenant    text REFERENCES agents_memory.teams(tenant) ON DELETE CASCADE,
    name           text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    prompt         text NOT NULL CHECK (length(prompt) BETWEEN 1 AND 16000),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (scope = 'personal' AND team_tenant IS NULL AND tenant = owner_user_id)
        OR (scope = 'team' AND team_tenant IS NOT NULL AND tenant = team_tenant)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS prompt_templates_personal_name_uidx
    ON agents_memory.prompt_templates (tenant, owner_user_id, name)
    WHERE scope = 'personal';
CREATE UNIQUE INDEX IF NOT EXISTS prompt_templates_team_name_uidx
    ON agents_memory.prompt_templates (tenant, name)
    WHERE scope = 'team';
CREATE INDEX IF NOT EXISTS prompt_templates_scope_updated_idx
    ON agents_memory.prompt_templates (tenant, scope, updated_at DESC);

DROP TRIGGER IF EXISTS trg_prompt_templates_updated_at ON agents_memory.prompt_templates;
CREATE TRIGGER trg_prompt_templates_updated_at
    BEFORE UPDATE ON agents_memory.prompt_templates
    FOR EACH ROW EXECUTE FUNCTION agents_memory.set_updated_at();
