-- 0026 (rescue final review, AMFIX-1): a citation keeps the label it was recorded with.
-- recall attaches a source to the finding of that label (recall_select._assign_citations) and
-- read the label from sources.metadata: one row per (scope, source_ref, source_version), which
-- the newest citation overwrites. One document cited for two claims moved the first claim's
-- citations to the second.
-- claim_provenance.source_label is per citation: record_claim_provenance fills it from
-- source_metadata['label'] when that is a string.
-- The backfill below is deliberately narrow: only a citation that is its source's only one in the
-- investigation takes the shared row's label, which is then its own. A source cited for several
-- claims keeps NULL (which citation the label belonged to is no longer knowable) and recall
-- matches it by the claim's text, as before the label match existed.
-- Migrate before you deploy a platform built from 0026 on: its recall selects the column. A
-- build from before 0026 writes citations without it, so a citation recorded between the two
-- carries no label and is matched by text.
-- No GRANT: am_app already has DML here.
-- Rollback: rollback/0026_claim_provenance_source_label.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.claim_provenance ADD COLUMN IF NOT EXISTS source_label text;

UPDATE agents_memory.claim_provenance p
   SET source_label = s.metadata->>'label'
  FROM agents_memory.sources s
 WHERE s.id = p.source_id
   AND p.source_label IS NULL
   AND jsonb_typeof(s.metadata->'label') = 'string'
   AND (SELECT count(*) FROM agents_memory.claim_provenance x WHERE x.source_id = s.id) = 1;
