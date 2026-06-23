# Data Migration

## M1 — Migration 0003 scope (additive only) ✅

The Phase 4 migration (`0003_apikey_identity.sql`) is strictly additive:

- `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for `sub`, `label`, `host`,
  `revoked_at`, `tenant_origin` (NOT NULL DEFAULT 'legacy')
- New CHECK constraint `provisioned_sub_required` (dropped-if-exists first,
  so re-applying is safe)
- New index `api_keys_sub_idx` on `(sub)` — non-CONCURRENT, but the table
  is small (pre-Phase-4 it holds only hand-seeded rows)

The redundant `UPDATE` (see R3) was dropped during this review.

## M2 — No rollback migration

**Severity:** INFORMATIONAL

No corresponding down-migration exists. This is consistent with the project
convention (the other two migrations are also one-way). Rolling back would
require dropping the new columns and index, which would destroy any
provisioned-key rows created since apply.

**Decision:** Acceptable. The migration is additive-only, so skipping it on
rollback leaves orphan columns but no data loss. If we ever need a true
rollback path, add `0004_drop_apikey_identity.sql`.

## M3 — Lock duration

**Severity:** INFORMATIONAL

Non-CONCURRENT `CREATE INDEX` takes an exclusive lock. For `api_keys` at
current row counts (<<1000), lock hold time is milliseconds. No concern until
the table grows orders of magnitude; revisit if we ever migrate this at scale.
