-- 0021 (RC-43, MCQ-05): the index outbox. Each memory, finding, ruled-out direction and claim
-- whose copy belongs in the RAGFlow index gets a row here in the same transaction as the write.
-- The row is deleted once the copy is confirmed; agents_memory/memory/index_outbox.py retries the
-- rest with backoff and re-enqueues a whole workspace on rebuild. Pointers only: the text is
-- read from the source row at copy time, so forget and redact never leave a copy behind here.
-- Rollback: rollback/0021_index_outbox.down.sql.
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS agents_memory.index_outbox (
    event_id        uuid        PRIMARY KEY,
    tenant          text        NOT NULL,
    user_id         text        NOT NULL,
    attempts        integer     NOT NULL DEFAULT 0,
    last_error      text,
    -- The writing process tries first; the drain takes over only after this delay.
    next_attempt_at timestamptz NOT NULL DEFAULT now() + interval '5 minutes',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS index_outbox_due_idx ON agents_memory.index_outbox (next_attempt_at);

DROP POLICY IF EXISTS am_tenant_rw ON agents_memory.index_outbox;
CREATE POLICY am_tenant_rw ON agents_memory.index_outbox FOR ALL TO am_app
    USING (tenant = (SELECT agents_memory.am_tenant()))
    WITH CHECK (tenant = (SELECT agents_memory.am_tenant()));
ALTER TABLE agents_memory.index_outbox ENABLE ROW LEVEL SECURITY;
