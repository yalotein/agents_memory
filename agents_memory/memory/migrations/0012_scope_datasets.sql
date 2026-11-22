-- Bind each workspace (scope) to its RAGFlow dataset by id (ARCH-03, SECU-03, FEAT-05).
-- No SQL backfill: SQL cannot reach RAGFlow. The first resolution of a scope does one
-- legacy-name lookup and pins the id; move_projections (P3-3) does it for every scope.
-- No teams trigger: teams are archived, never hard-deleted (P3-8).
-- No per-table GRANT statements: ALTER DEFAULT PRIVILEGES for role am_migrate
-- (0001_initial.sql) already grants am_app DML on new tables.
CREATE TABLE IF NOT EXISTS agents_memory.scope_datasets (
    scope_id   text NOT NULL CHECK (length(scope_id) BETWEEN 1 AND 300),
    purpose    text NOT NULL DEFAULT 'documents' CHECK (purpose IN ('documents', 'memory')),
    dataset_id text NOT NULL UNIQUE CHECK (length(dataset_id) BETWEEN 1 AND 256),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (scope_id, purpose)
);

-- Annotations are looked up per document, not per mutable dataset id.
CREATE INDEX IF NOT EXISTS document_annotations_doc_idx
    ON agents_memory.document_annotations (tenant, document_id, created_at DESC);
DROP INDEX IF EXISTS agents_memory.document_annotations_lookup_idx;
