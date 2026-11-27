# A remember replayed after an archived team's purge may recreate investigation rows

Status: open, low. Recorded 2026-11-27 by the final review's records (the fixer's observation
under finding AMDOOR-4 of its first round; agents_debate's register row NEW-689). Read, not run.

## What is wrong

`record_memory` answers CONFLICT when a `remember` is replayed under the idempotency key of a
memory that retention has purged (`agents_memory/memory/repo_memories.py:160-164`; the fix of
AMDOOR-4), so the replay rolls back and writes nothing. The three investigation records use the
same statement shape without that guard: `record_finding`, `record_ruled_out` and
`record_claim_provenance` each write with `INSERT ... ON CONFLICT (event_id) DO NOTHING`
(`agents_memory/memory/repo_investigations.py:94`, `:153`, `:346`).

A team's retention window does not reach an investigation's rows (the open issue
[`retention-window-skips-investigations`](2026-11-27-retention-window-skips-investigations.md)),
so today only the purge of an archived team removes them. Whether a replay after that purge
reaches the three statements was not traced, and nothing was run.

## Risk

If it does, a replayed `remember` brings back a finding, a ruled-out line or a provenance row of
an archived team under the old event: the defect AMDOOR-4 closed for memories, on three other
records.

## Proposed fix

Trace the three roads on the tier-2 database: archive a team, purge it, replay each event. If a
row comes back, raise CONFLICT in each record as `record_memory` does (the event was not created
and the insert still returns a row), with one Postgres test per record.

## Acceptance checks

- One test per record: purge, replay, CONFLICT and no row.
- Or, if the roads cannot reach the statements, a test that pins why, and this issue closed with
  it.

## Why recorded, not fixed

The fixer of AMDOOR-4 read the statement shape and recorded the observation; the trace needs the
tier-2 database and the archive-and-purge road, which the records step may not run.
