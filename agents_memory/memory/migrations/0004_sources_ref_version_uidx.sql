-- Phase 5: sources uniqueness for the citation upsert (integrity polish,
-- scenario-gaps item 7 / wedge-gap closure stream 3).
-- Additive; nothing from earlier migrations is altered or dropped.
--
-- Motivation: record_claim_provenance previously INSERTed a new sources row
-- per citation event (ON CONFLICT only guarded event_id replays), so N
-- citations of the same document produced N duplicate source rows. The repo
-- now upserts by (tenant, user_id, investigation_id, source_ref,
-- source_version); this unique index is what makes the upsert conflict-safe —
-- and race-safe under concurrent citation writers. NULLS NOT DISTINCT (PG15+;
-- CI runs PG16) so an unspecified source_version still dedupes against another
-- unspecified one.

-- Backfill: collapse pre-existing duplicates, keeping the OLDEST row per
-- (scope, ref, version), and repoint claim_provenance.source_id at the keeper
-- FIRST — the FK would otherwise block the duplicate delete. GROUP BY treats
-- NULL versions as one group, matching the index's NULLS NOT DISTINCT.
WITH keepers AS (
    SELECT (array_agg(id ORDER BY created_at, id))[1] AS keep_id,
           tenant, user_id, investigation_id, source_ref, source_version
    FROM agents_memory.sources
    GROUP BY tenant, user_id, investigation_id, source_ref, source_version
)
UPDATE agents_memory.claim_provenance p
SET source_id = k.keep_id
FROM agents_memory.sources s
JOIN keepers k
  ON  k.tenant = s.tenant
  AND k.user_id = s.user_id
  AND k.investigation_id = s.investigation_id
  AND k.source_ref = s.source_ref
  AND k.source_version IS NOT DISTINCT FROM s.source_version
WHERE p.source_id = s.id
  AND s.id <> k.keep_id;

WITH keepers AS (
    SELECT (array_agg(id ORDER BY created_at, id))[1] AS keep_id,
           tenant, user_id, investigation_id, source_ref, source_version
    FROM agents_memory.sources
    GROUP BY tenant, user_id, investigation_id, source_ref, source_version
)
DELETE FROM agents_memory.sources s
USING keepers k
WHERE s.tenant = k.tenant
  AND s.user_id = k.user_id
  AND s.investigation_id = k.investigation_id
  AND s.source_ref = k.source_ref
  AND s.source_version IS NOT DISTINCT FROM k.source_version
  AND s.id <> k.keep_id;

CREATE UNIQUE INDEX IF NOT EXISTS sources_ref_version_uidx
    ON agents_memory.sources (tenant, user_id, investigation_id, source_ref, source_version)
    NULLS NOT DISTINCT;
