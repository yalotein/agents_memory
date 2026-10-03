# `init-db.sql` / `create_provisioning_table.sql` are orphan artifacts presented as ops

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

**RESOLVED 2026-10-03 (delete option).** Both scripts are deleted:
`scripts/init-db.sql` + `scripts/create_provisioning_table.sql` (nothing executed
them; grep over `extensions/ tests/ scripts/` shows no live code references).
Doc claims removed in the same change: `docs/architecture/repository-layout.md:28`
(ops line), `docs/architecture/memory-and-persistence.md` (the "applied
separately" paragraph is neutralized — records the deletion and that no live
analogues remain), `docs/architecture/testing-and-development.md` (dev-scripts
table row dropped). Data-layer review finding **F3** (divergent DDL strategies)
has no dedicated issue; it is tracked via this closeout note (pointer added in
`memory-and-persistence.md`). **Owner-gated, no repo action:** if `init-db.sql`
was ever applied to the Pigsty Postgres, the owner should drop its unqualified
`public` tables (`agent_requests`, `session_history`, `agent_metrics`,
`agent_heartbeats`, `document_vectors`). Residual: `scripts/README.md` still
indexes the two files (file reserved to another lane; link targets now gone).
`pytest tests/test_auth_app.py -q` green; ruff clean. Body below kept for the
record.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[feature-implementation](../review/2026-09-04-codespace-review/feature-implementation.md) (Low),
[security #7](../review/2026-09-04-codespace-review/security.md). (The Medium variants —
schema ownership, three divergent DDL strategies — are
[data-layer F2/F3/F4](../review/2026-09-04-codespace-review/data-layer.md); fixing this issue
as scoped also closes the Low security angle.)

## What is wrong

- `scripts/init-db.sql` defines `agent_requests`, `session_history`, `agent_metrics`,
  `agent_heartbeats`, `document_vectors` with unqualified names in `public`, no tenant
  columns, no RLS, and only commented-out grants (`init-db.sql:28-169`). Its own header
  admits it is *not* auto-mounted, and **no code in the repo reads or writes any of its
  five tables**. Yet `docs/architecture/repository-layout.md:28` records it as ✅ "applied
  separately against the external Pigsty Supabase Postgres" — i.e. dead unprotected tables
  may exist in `public` on the shared instance, contradicting the never-`public`
  discipline enforced everywhere else.
- `scripts/create_provisioning_table.sql` builds a `user_provisioning` table whose RLS
  policies guard a code path that is deliberately disabled
  (`auth/provisioning.py` returns `provisioned: False` and never writes). `CREATE POLICY`
  has no `IF NOT EXISTS`, so re-running the script errors.

## Risk

Low as shipped (nothing executes the SQL); real if anyone auto-mounts `init-db.sql` —
ungranted, un-RLS'd content tables land next to the fleet DB with default permissions.

## Bounded fix prompt

Decide per file: **delete** both scripts and their ✅ claims in
`docs/architecture/repository-layout.md` (and the `component-status.md` row, in the same
change), or **migrate** the still-wanted ideas into the tracked
`extensions/memory/migrations/` chain under the `agents_memory` schema. If `init-db.sql`
was ever applied to the Pigsty Postgres, drop those `public` tables and record that in the
practices doc.

## Acceptance checks

- The two files are gone (or reduced to a pointer comment) and no doc still claims them as
  applied ops.
- `grep -rn "agent_requests\|session_history\|document_vectors" extensions/ tests/ scripts/`
  finds no live references outside history/plan docs.
