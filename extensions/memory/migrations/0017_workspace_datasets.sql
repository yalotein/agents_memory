-- 0017 (P11-1, ARCH-09): a workspace binds its default documents dataset as (<ws>, 'documents')
-- and up to 20 named ones as ('<ws>::ds::<12 hex>', 'documents'). Additive: rc1 readers keep
-- using (scope_id, purpose). A new key form must change this CHECK and the generated columns together.
-- Pre-flight: SELECT count(*) FROM agents_memory.scope_datasets WHERE strpos(scope_id, '::') > 0
-- must be 0, otherwise ADD CONSTRAINT fails and the whole run rolls back.
SET LOCAL lock_timeout = '5s';
ALTER TABLE agents_memory.scope_datasets
  ADD COLUMN IF NOT EXISTS workspace_id text GENERATED ALWAYS AS (split_part(scope_id, '::', 1)) STORED,
  ADD COLUMN IF NOT EXISTS is_default boolean
      GENERATED ALWAYS AS (strpos(scope_id, '::') = 0 AND purpose = 'documents') STORED,
  ADD COLUMN IF NOT EXISTS name text CHECK (name IS NULL OR (name = btrim(name)
      AND char_length(name) BETWEEN 1 AND 64 AND name !~ '[[:cntrl:]]')),
  ADD COLUMN IF NOT EXISTS created_by text;
ALTER TABLE agents_memory.scope_datasets DROP CONSTRAINT IF EXISTS scope_datasets_key_shape;
ALTER TABLE agents_memory.scope_datasets ADD CONSTRAINT scope_datasets_key_shape CHECK (
    strpos(scope_id, '::') = 0
    OR (purpose = 'documents'
        AND split_part(scope_id, '::', 1) <> ''
        AND split_part(scope_id, '::', 3) ~ '^[0-9a-f]{12}$'
        AND scope_id = split_part(scope_id, '::', 1) || '::ds::' || split_part(scope_id, '::', 3)));
CREATE INDEX IF NOT EXISTS scope_datasets_workspace_idx ON agents_memory.scope_datasets (workspace_id, purpose);
CREATE UNIQUE INDEX IF NOT EXISTS scope_datasets_name_uidx
    ON agents_memory.scope_datasets (workspace_id, lower(name)) WHERE name IS NOT NULL;
