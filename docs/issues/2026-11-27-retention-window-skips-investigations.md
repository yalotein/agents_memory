# A team's retention window never reaches a published debate

Status: open, medium. Recorded 2026-11-27 by the final review of the three-layer rescue (finding
AMMEM-4). The usage page now states the scope; the window itself is unchanged.

## What is wrong

A team owner sets a window with `am teams retention set <team> <days>`. The daily job then purges
the team's `memories` rows older than the window and nothing else an investigation holds:
`findings`, `ruled_out`, `sources`, `claim_provenance` and their `claim_content` rows stay.

- `agents_memory/memory/retention.py:239` runs `_purge_memories`, which selects and deletes
  `memories` only (`retention.py:311-388`).
- The rest of a run is `retention_documents.py`: documents and annotations. No purge reads the
  investigation tables for a team that is not archived. They are deleted only for an archived
  team, by `purge_archived_team` (`retention_documents.py:253`) over `_ARCHIVE_TABLES`
  (`retention_documents.py:34-41`).
- `docs/usage/retention.md` defined the window as the number of days a team keeps its memories,
  and its list of what a run deletes did not say that investigations are left out.

agents_debate publishes an ended debate as an investigation (`start_investigation`,
`record_finding`, `record_ruled_out`, `record_claim_provenance`). For a team that publishes
debates, the notes the window reaches are a small part of what the team keeps.

## Risk

An owner who sets a 30-day window to bound what the team keeps still has every debate it ever
published, sources and quotes included, recalled in full and present in every backup. The job
prints `purged 0` and exits 0, so nothing tells them.

## Proposed fix

Two ways forward; the choice is an owner's.

1. **Keep the scope and say so.** Done on 2026-11-27: the usage page has a section
   "What the window does not reach" and the term is defined over notes.
2. **Extend the window to investigations.** Next to `_purge_memories`, a bounded-batch purge
   selects the team's `findings`, `ruled_out` and `claim_provenance` rows with
   `created_at < cutoff`; for each it deletes the index copy first (a failed delete keeps the
   row for the next run, as `_purge_index_copy` does for memories), then the row, then appends
   one ledger event as `memory_retention_purged` does, then sweeps orphan `claim_content` rows
   (`_CLAIM_CONTENT_ORPHAN_SWEEP` already takes captured ids). A `sources` row goes when no
   remaining `claim_provenance` references it. Decisions it needs first: whether a finding
   survives the purge of its provenance, what a dry run counts, and whether `investigation_events`
   rows stay (the ledger is never deleted today).

## Acceptance checks (for option 2)

- A team with a policy and a debate older than the window: a real run deletes its findings,
  ruled-out lines, provenance and content rows; `recall_investigation` and `get_provenance`
  return nothing of them; no `claim_content` row of the team remains.
- Each purged row's index copy is confirmed deleted before the row goes; a failing index keeps
  the row, and the next run retries it.
- A dry run counts them and writes nothing. A team without a policy and a personal workspace
  are untouched.

## Why recorded, not fixed

Whether a team's window should delete debates it published is a product decision: a debate is a
record a team may want to keep longer than its notes. Option 2 also needs those decisions before
any code is written, so it is larger than the final review's fix pass.
