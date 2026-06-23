-- Phase 4: identity provenance for provisioned API keys.
-- Additive only; existing hand-seeded keys keep working as tenant_origin='legacy'.

ALTER TABLE agents_memory.api_keys
    ADD COLUMN IF NOT EXISTS sub text,
    ADD COLUMN IF NOT EXISTS label text,
    ADD COLUMN IF NOT EXISTS host text,
    ADD COLUMN IF NOT EXISTS revoked_at timestamptz,
    ADD COLUMN IF NOT EXISTS tenant_origin text NOT NULL DEFAULT 'legacy';

-- New provisioned keys must carry a Supabase identity, but legacy keys are exempt.
ALTER TABLE agents_memory.api_keys
    DROP CONSTRAINT IF EXISTS provisioned_sub_required;
ALTER TABLE agents_memory.api_keys
    ADD CONSTRAINT provisioned_sub_required
        CHECK (sub IS NOT NULL OR tenant_origin = 'legacy');

CREATE INDEX IF NOT EXISTS api_keys_sub_idx
    ON agents_memory.api_keys (sub);

-- NOTE: no backfill UPDATE needed. Adding tenant_origin with NOT NULL DEFAULT
-- 'legacy' (PG11+ fast-default) already populated existing rows with 'legacy'.
