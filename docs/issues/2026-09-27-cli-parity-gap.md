# 2026-09-27 — CLI does not expose the new wedge capabilities

> **STATUS: FULLY RESOLVED 2026-09-29** (close-all-open-issues sweep, lane B) —
> the one remaining crumb landed: repo-level `list_investigations` gained an
> optional `namespace` filter (`repo.py`) and the MCP `list_investigations`
> tool exposes it, defaulting to `namespace="investigation"` so the MCP
> listing is de-noised (general-memory uuid5 event groups stay hidden unless
> explicitly requested).  The investigation namespace is identified
> structurally — its groups are exactly those opened by
> `investigation_started`; other namespaces match on the
> `memory_recorded` payload.  TDD in `test_repo.py` + `test_server.py`;
> live-verified against the real store (filtered + unfiltered listings,
> rolled-back transaction, zero residue).  The CLI / skill `list` verbs were
> deliberately NOT extended — neither exposes a namespace flag, and the lane
> brief forbids expanding surface beyond the crumb (the CLI keeps its
> display-side `_is_investigation_row` heuristic).
>
> **RESOLVED 2026-09-27** (same day) by the pg-native four-surfaces plan
> ([`../changelogs/2026-09-27-pg-native-four-surfaces.md`](../changelogs/2026-09-27-pg-native-four-surfaces.md)):
> `am recall` gained `--since/--until/--cross-scope`, `am investigations` gained window
> flags, `am redact-quote` exists, and `am keys mint/list/revoke --local` provide a
> Postgres-native bootstrap with no Supabase. The investigations-listing noise was fixed at
> the CLI seam; the cleaner repo-level filter (`verb='investigation_started'` groups,
> which also fixed the MCP listing) was the one remaining crumb — landed 2026-09-29
> as the `namespace` filter described above.
>
> **Follow-up (same day, four-surface parity pass):** `am start`, `am ruled-out`,
> `am remember`, and `am forget` were added over the same DSN-direct seam
> ([`../changelogs/2026-09-27-four-surface-parity.md`](../changelogs/2026-09-27-four-surface-parity.md)).
> Deliberately still CLI-absent: the agent-shaped record verbs (`record-finding`,
> `record-ruled-out`, `record-provenance`) and `provenance` — thin over the same seam, but
> deferred as low-value for a human operator; the verb × surface matrix
> ([`../architecture/four-surface-parity.md`](../architecture/four-surface-parity.md)) is
> the ledger if that decision is revisited.

## What is wrong

The 2026-09-27 wedge fixes
([`../changelogs/2026-09-27-personal-memory-wedge-fixes.md`](../changelogs/2026-09-27-personal-memory-wedge-fixes.md))
landed at the repo + MCP level only. The `am` CLI (`extensions/memory/cli.py`) was not
extended:

- `am recall` has `--narrate`/`--json` but **no `since`/`until`, no `--cross-scope`**.
- `am investigations` has **no window flags**.
- There is **no `am redact-quote` verb** — redaction is MCP-only.
- Live-run finding (same day): `list_investigations` surfaces general-memory event groups
  (uuid5, title-less, 0 counts) as if they were investigations — the listing groups raw
  event groups without filtering to the `investigation` namespace.

## Risk

Human operators (the CLI's audience) cannot reach the new time-window / cross-scope /
redaction capabilities, and the investigations listing is noisier than its name claims.
Low severity — the MCP surface is complete — but the CLI now trails the MCP contract.

## Bounded fix prompt

Add `--since/--until` to `am recall` and `am investigations`, `--cross-scope` to
`am recall`, and an `am redact-quote <provenance_id>` verb; all params already exist at
repo level (`_parse_time_window`, `recall_memories(cross_scope=...)`,
`redact_claim_content`) — the CLI work is wiring + tests only. Separately, filter
`list_investigations` to real investigation scopes (or label event-group rows).

## Acceptance checks

- CLI tests mirroring the MCP tool tests (window boundaries, cross-scope isolation,
  redact idempotence).
- `am recall --since …` and `am redact-quote …` verified live against a local Postgres.

## Why deferred

Out of the goal's scope (the goal covered repo + MCP + tests); recorded from the
2026-09-27 live-verification run so the CLI parity gap is not lost.
