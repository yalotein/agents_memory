-- Phase 1: generic memory projection for agent-agnostic remember/recall/forget.
-- This is additive; nothing from 0001_initial.sql is altered or dropped.

-- Reusable updated_at trigger function (idempotent).
CREATE OR REPLACE FUNCTION agents_memory.set_updated_at()
RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE IF NOT EXISTS agents_memory.memories (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant          text NOT NULL,
    user_id         text NOT NULL,
    investigation_id uuid NOT NULL,          -- event-log grouping id (synthetic for non-investigation namespaces)
    namespace       text NOT NULL DEFAULT 'default',
    thread_id       text NOT NULL,
    kind            text NOT NULL CHECK (kind IN ('preference','fact','episode','decision','note','summary')),
    content         text,
    tags            jsonb NOT NULL DEFAULT '{}'::jsonb,
    event_id        uuid UNIQUE NOT NULL REFERENCES agents_memory.investigation_events(id),
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active','forgotten')),
    content_id      uuid REFERENCES agents_memory.claim_content(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- Scoped recall + list ordering.
CREATE INDEX IF NOT EXISTS memories_scope_idx
    ON agents_memory.memories (tenant, user_id, namespace, thread_id, created_at DESC, id);

-- Kind-filtered recall.
CREATE INDEX IF NOT EXISTS memories_kind_idx
    ON agents_memory.memories (tenant, user_id, kind, created_at DESC);

-- Event-to-projection lookup for idempotency and rebuild.
CREATE INDEX IF NOT EXISTS memories_event_idx
    ON agents_memory.memories (event_id);

-- Auto-update updated_at.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_memories_updated_at'
          AND tgrelid = 'agents_memory.memories'::regclass
    ) THEN
        CREATE TRIGGER trg_memories_updated_at
            BEFORE UPDATE ON agents_memory.memories
            FOR EACH ROW
            EXECUTE FUNCTION agents_memory.set_updated_at();
    END IF;
END $$;

-- am_app already inherits DML via ALTER DEFAULT PRIVILEGES from 0001_initial.sql.
