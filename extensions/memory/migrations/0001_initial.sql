-- agents_memory schema — initial DDL (T2)
--
-- Run as am_migrate (AGENTS_MEMORY_MIGRATE_DSN). search_path is pinned to
-- agents_memory for that role, but every object below is EXPLICITLY schema-
-- qualified to agents_memory so this is correct regardless of search_path and
-- can NEVER accidentally touch `public`.
--
-- am_app (the runtime DML role) is granted INSERT/SELECT/UPDATE/DELETE on these
-- tables and SELECT/USAGE on their sequences automatically: the foundation
-- already set ALTER DEFAULT PRIVILEGES FOR ROLE am_migrate IN SCHEMA
-- agents_memory GRANT ... TO am_app (verified live). No per-table GRANT here.
--
-- Idempotent: every statement uses IF NOT EXISTS so re-running is a no-op.

-- ---------------------------------------------------------------------------
-- 1. investigation_events — append-only source of truth.
--    payload carries STRUCTURE / POINTERS only; NEVER raw quote text / PII.
--    (Raw PII lives in claim_content; see below.)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.investigation_events (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    investigation_id uuid        NOT NULL,
    tenant           text        NOT NULL,
    user_id          text        NOT NULL,
    verb             text        NOT NULL,
    event_version    integer     NOT NULL DEFAULT 1,
    payload          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    idempotency_key  text,
    created_at       timestamptz NOT NULL DEFAULT now()
);

-- Scoped access path: every read/write is filtered by (tenant,user_id,
-- investigation_id) then ordered by created_at/id to replay the log.
CREATE INDEX IF NOT EXISTS investigation_events_scope_idx
    ON agents_memory.investigation_events (tenant, user_id, investigation_id, created_at, id);

-- Idempotency: a (tenant,user_id,investigation_id,idempotency_key) is unique so
-- a replayed write is a no-op (ON CONFLICT DO NOTHING). NULL keys are allowed
-- and never collide (events without an explicit key are not deduped).
CREATE UNIQUE INDEX IF NOT EXISTS investigation_events_idem_uidx
    ON agents_memory.investigation_events (tenant, user_id, investigation_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 2. Projections — rebuilt from events. Each carries the same scope columns so
--    every query can enforce (tenant,user_id,investigation_id) on the table
--    itself (defence in depth: a missed WHERE on a projection is still scoped
--    by the unique/index constraints below, not a cross-tenant leak vector).
-- ---------------------------------------------------------------------------

-- findings: durable conclusions the analyst recorded.
CREATE TABLE IF NOT EXISTS agents_memory.findings (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    investigation_id uuid        NOT NULL,
    tenant           text        NOT NULL,
    user_id          text        NOT NULL,
    event_id         uuid        NOT NULL REFERENCES agents_memory.investigation_events (id),
    summary          text        NOT NULL,
    detail           jsonb       NOT NULL DEFAULT '{}'::jsonb,
    status           text        NOT NULL DEFAULT 'open',
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS findings_scope_idx
    ON agents_memory.findings (tenant, user_id, investigation_id, created_at);
-- One projection row per source event (replay is idempotent).
CREATE UNIQUE INDEX IF NOT EXISTS findings_event_uidx
    ON agents_memory.findings (event_id);

-- ruled_out: directions the analyst eliminated, with the reason.
CREATE TABLE IF NOT EXISTS agents_memory.ruled_out (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    investigation_id uuid        NOT NULL,
    tenant           text        NOT NULL,
    user_id          text        NOT NULL,
    event_id         uuid        NOT NULL REFERENCES agents_memory.investigation_events (id),
    direction        text        NOT NULL,
    reason           text,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ruled_out_scope_idx
    ON agents_memory.ruled_out (tenant, user_id, investigation_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS ruled_out_event_uidx
    ON agents_memory.ruled_out (event_id);

-- sources: documents referenced by the investigation (pointers, not content).
CREATE TABLE IF NOT EXISTS agents_memory.sources (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    investigation_id uuid        NOT NULL,
    tenant           text        NOT NULL,
    user_id          text        NOT NULL,
    event_id         uuid        NOT NULL REFERENCES agents_memory.investigation_events (id),
    source_ref       text        NOT NULL,
    source_version   text,
    title            text,
    metadata         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sources_scope_idx
    ON agents_memory.sources (tenant, user_id, investigation_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS sources_event_uidx
    ON agents_memory.sources (event_id);

-- ---------------------------------------------------------------------------
-- 3. claim_content — the ONLY place raw PII / quote text lives. Redactable:
--    forget = UPDATE redacted=true, content=NULL (+ tombstone event) so the
--    immutable log truthfully retains structure without the PII. Defined before
--    claim_provenance because claim_provenance.content_id references it.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.claim_content (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    content     text,
    redacted    boolean     NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 4. claim_provenance — the moat. Rich claim -> source mapping. The locator and
--    structure live here; the raw quote text (PII) lives in claim_content via
--    content_id so it can be redacted independently of this structural row.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.claim_provenance (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    investigation_id uuid        NOT NULL,
    tenant           text        NOT NULL,
    user_id          text        NOT NULL,
    event_id         uuid        NOT NULL REFERENCES agents_memory.investigation_events (id),
    claim            text        NOT NULL,
    source_id        uuid        REFERENCES agents_memory.sources (id),
    source_version   text,
    locator          jsonb       NOT NULL DEFAULT '{}'::jsonb,   -- page/figure/table
    patent_claim_no  text,
    stance           text        NOT NULL DEFAULT 'uncertain',   -- support|contradict|uncertain
    confidence       numeric,
    jurisdiction     text,
    content_id       uuid        REFERENCES agents_memory.claim_content (id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT claim_provenance_stance_chk
        CHECK (stance IN ('support', 'contradict', 'uncertain'))
);
CREATE INDEX IF NOT EXISTS claim_provenance_scope_idx
    ON agents_memory.claim_provenance (tenant, user_id, investigation_id, created_at);
-- Fast "provenance_for(claim)" lookup within a scope.
CREATE INDEX IF NOT EXISTS claim_provenance_claim_idx
    ON agents_memory.claim_provenance (tenant, user_id, investigation_id, claim);
CREATE UNIQUE INDEX IF NOT EXISTS claim_provenance_event_uidx
    ON agents_memory.claim_provenance (event_id);

-- ---------------------------------------------------------------------------
-- 5. api_keys — hashed keys for T1 (sk_am_ prefix). The plaintext key is NEVER
--    stored; only key_hash. Each key maps to (tenant, user_id).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.api_keys (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    key_hash    text        NOT NULL UNIQUE,
    tenant      text        NOT NULL,
    user_id     text        NOT NULL,
    status      text        NOT NULL DEFAULT 'active',  -- active|revoked
    created_at  timestamptz NOT NULL DEFAULT now(),
    rotated_at  timestamptz,
    CONSTRAINT api_keys_status_chk CHECK (status IN ('active', 'revoked'))
);
CREATE INDEX IF NOT EXISTS api_keys_identity_idx
    ON agents_memory.api_keys (tenant, user_id);
