# A remember replayed after an archived team's purge may recreate investigation rows

Status: resolved 2026-11-28, low. Recorded 2026-11-27 by the final review's records (the fixer's
observation under finding AMDOOR-4 of its first round; agents_debate's register row NEW-689).
Read, not run, until the trace of 2026-11-28: no replay reaches the three statements
([Outcome](#outcome-2026-11-28)).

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

## Outcome (2026-11-28)

Traced on a real Postgres 16: a throwaway database started for the trace with the gate's own
recipe (`scripts/gate_local.sh`: provision, migrate, row-level security on) and removed after
it, not the tier-2 database. **No replay reaches the three statements, and no row comes
back.** No product code changed; three tests pin why.

The road, for each record, through the real functions: `record_finding`, `record_ruled_out` and
`record_claim_provenance` as `am_app`; the team archived as the route archives it
(`team_lifecycle.archive_team`); the purge as the job runs it (`retention.enforce_team_retention`
over the maintenance DSN); then the call replayed under the same key, with the same request and
with another one.

- **As deployed** (row-level security on), the replay is refused twice before the store. The
  archive revoked the team's key (`revoked`, reason `team_deleted`), and `KeyResolver.resolve`
  refuses it (`AuthError`, reason `revoked`). A call that reaches the repo anyway stops at the
  context gate: `NOT_FOUND` after one statement, `am_set_context`, because the archive deleted
  every membership.
- **Past the context gate** (the kill switch, the rollback of 0019, where `am_app` itself
  reaches the event append), the replay runs four statements for a finding or a ruled-out line
  and five for a provenance, and none is the projection `INSERT`: the event `INSERT` meets the
  key's event and does nothing, the key's event is read, the stored fingerprint is read (the row
  is gone, so there is none to compare and any request passes), and a provenance's row is looked
  up. The purge keeps the event (the ledger is never deleted), so `_append_event` answers
  `created = False`, and each of the three `INSERT`s runs only when the event was created
  (`agents_memory/memory/repo_investigations.py`: `if created:` in `record_finding` and
  `record_ruled_out`, the `else` of `if not created:` in `record_claim_provenance`).
- **The tables** after every replay: no row under the old event, no row of the team in
  `findings`, `ruled_out`, `claim_provenance` or `sources`, and one event under each key.
- **The control:** the same road on a memory answers `CONFLICT` (`details.object`
  `idempotency_key`) for both requests past the gate, the fix of AMDOOR-4, so the road does
  reach the store.

What such a replay answers past the gate, left as it is: `record_finding` and `record_ruled_out`
answer as a first write does, naming the purged event (for another request, with that request's
text); `record_claim_provenance` answers without `provenance_id`. Nothing is written and no door
reaches these answers (the key is revoked, the gate refuses), so answering `CONFLICT` there, as
`record_memory` does, would change a contract for an answer no caller can get. It is noted here
for the owner, not made.

Tests, one per record (`agents_memory/memory/test_replay_after_purge.py`, Postgres, commit
`4a319deb`):

- `test_a_finding_replayed_under_the_key_of_a_purged_row_is_not_written_again`
- `test_a_ruled_out_line_replayed_under_the_key_of_a_purged_row_is_not_written_again`
- `test_a_provenance_row_replayed_under_the_key_of_a_purged_row_is_not_written_again`

Each writes the record through the repo as `am_app`, archives the team, runs the purge, checks
that the row is gone and the event kept, sees the replay refused `NOT_FOUND` as deployed, then
turns row-level security off inside the rolled-back transaction and replays twice: the replay
reaches the event `INSERT`, never the projection `INSERT`, and the team keeps no row. With each
road opened on purpose in a working tree (the `INSERT` taken out from under `created`), all
three fail with "the replay reached the projection INSERT".
