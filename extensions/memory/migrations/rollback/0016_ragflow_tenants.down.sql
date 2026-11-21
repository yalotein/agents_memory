-- Hand-run rollback for 0016 (owner DSN; never applied automatically).
-- Refuses while any tenant still holds a sealed token or owns live documents: dropping the
-- table would lose the only copy of those tokens. Retire every tenant first.
DO $$
BEGIN
    IF to_regclass('agents_memory.ragflow_tenants') IS NOT NULL AND EXISTS (
        SELECT 1 FROM agents_memory.ragflow_tenants
        WHERE token_sealed IS NOT NULL OR status IN ('migrating', 'active')
    ) THEN
        RAISE EXCEPTION '0016 rollback refused: retire every tenant first';
    END IF;
END
$$;
DROP TABLE IF EXISTS agents_memory.ragflow_migration_items;
DROP TABLE IF EXISTS agents_memory.ragflow_tenants;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0016_ragflow_tenants.sql';
