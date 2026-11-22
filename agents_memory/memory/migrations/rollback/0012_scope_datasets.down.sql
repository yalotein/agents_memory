-- Hand-run rollback for 0012 (owner DSN; never applied automatically).
-- Dropping scope_datasets loses every id binding; roll the code back to a release
-- before 0012 first, because 0012-aware code fails closed without the table.
DROP TABLE IF EXISTS agents_memory.scope_datasets;
CREATE INDEX IF NOT EXISTS document_annotations_lookup_idx
    ON agents_memory.document_annotations
       (tenant, dataset_id, document_id, created_at DESC);
DROP INDEX IF EXISTS agents_memory.document_annotations_doc_idx;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0012_scope_datasets.sql';
