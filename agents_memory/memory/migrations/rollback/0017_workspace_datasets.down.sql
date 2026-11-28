-- Hand-run rollback of 0017 with the owner DSN; rerunnable. Refuses while named datasets exist:
-- delete them through DELETE /am/v1/workspaces/{id}/datasets/{dataset_id} first.
-- A renamed default dataset loses its name.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0) THEN
    RAISE EXCEPTION '0017 rollback refused: named datasets exist; delete them through the owner route first';
  END IF;
END $$;
DROP INDEX IF EXISTS agents_memory.scope_datasets_name_uidx;
DROP INDEX IF EXISTS agents_memory.scope_datasets_workspace_idx;
ALTER TABLE agents_memory.scope_datasets DROP CONSTRAINT IF EXISTS scope_datasets_key_shape,
  DROP COLUMN IF EXISTS created_by, DROP COLUMN IF EXISTS name,
  DROP COLUMN IF EXISTS is_default, DROP COLUMN IF EXISTS workspace_id;
DELETE FROM agents_memory.schema_migrations WHERE filename = '0017_workspace_datasets.sql';
