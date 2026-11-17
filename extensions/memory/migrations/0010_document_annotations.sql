-- Persistent document highlights/annotations for personal and team workspaces.
-- Authorization is enforced by the MCP scope resolver plus the visibility
-- predicate in annotations.py; dataset_id is always checked against the
-- agents-memory scope's server-side RAGFlow binding before access.

CREATE TABLE IF NOT EXISTS agents_memory.document_annotations (
    annotation_id  uuid PRIMARY KEY,
    tenant         text NOT NULL,
    author_user_id text NOT NULL,
    dataset_id     text NOT NULL,
    document_id    text NOT NULL,
    quote          text,
    body           text NOT NULL DEFAULT '',
    locator        jsonb NOT NULL DEFAULT '{}'::jsonb,
    visibility     text NOT NULL CHECK (visibility IN ('private', 'team')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (length(document_id) BETWEEN 1 AND 256),
    CHECK (length(COALESCE(quote, '')) <= 8000),
    CHECK (length(body) <= 8000),
    CHECK (length(COALESCE(quote, '')) > 0 OR length(btrim(body)) > 0),
    CHECK (tenant ~ '^team_' OR visibility = 'private')
);

CREATE INDEX IF NOT EXISTS document_annotations_lookup_idx
    ON agents_memory.document_annotations
       (tenant, dataset_id, document_id, created_at DESC);
CREATE INDEX IF NOT EXISTS document_annotations_author_idx
    ON agents_memory.document_annotations
       (tenant, author_user_id, created_at DESC);

DROP TRIGGER IF EXISTS trg_document_annotations_updated_at
    ON agents_memory.document_annotations;
CREATE TRIGGER trg_document_annotations_updated_at
    BEFORE UPDATE ON agents_memory.document_annotations
    FOR EACH ROW EXECUTE FUNCTION agents_memory.set_updated_at();
