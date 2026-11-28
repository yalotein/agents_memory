# Three-layer rescue: agents_memory's rows

| | |
|---|---|
| **Date started** | 2026-11-21 |
| **Owner** | dev worker (agents_debate's coordinator ran the rows); the owner's items are on agents_debate's tracker and in [the issue index](../issues/README.md) |
| **Status** | `In progress`: every row of this half is done on `rescue/2026-11-21-memory-hardening` (`4a980994`), with the final review's fixes and its remainder; the full gate passed every step on `917fe882`, and the fast gate passed every step on `4a980994` in a clean environment (2026-11-28); the image step has no run on the last commit, for want of the owner's Docker engine; the branch was pushed on 2026-11-28 (head `c11abba5`, the records of this tree) and is open in pull request #16 against `main`, awaiting the owner's review, not merged |
| **Related** | [the rescue changelog](../changelogs/2026-11-22-three-layer-rescue.md), [the issue index](../issues/README.md); agents_debate's plan, design and findings register (its branch `review/2026-11-21-three-layer-review`) |

## Goal

Make agents_memory the memory layer and the identity provider that agents_debate's rescue plan
stands on: the plan's rows in this repository, each with its gate, so that agents_debate reads
and writes memory only through this platform's HTTP front door and stands on one identity.

## Context

The plan, its findings register and its rulings live in agents_debate (`docs/plans/2026-11-21-three-layer-rescue/`
and `docs/review/2026-11-21-three-layer-review/` on its branch `review/2026-11-21-three-layer-review`).
This file records what the plan did here and does not restate it. It was written on 2026-11-27
by the final whole-system review's records: until then this half was held by the handoff and one
changelog alone (the review's finding CRITIC-7, in its first and second rounds).

## Scope and execution log

Commits on `rescue/2026-11-21-memory-hardening`; what each did is in
[the rescue changelog](../changelogs/2026-11-22-three-layer-rescue.md).

| Date | Rows | Commits | The gate, by its record |
|---|---|---|---|
| 2026-11-21 | Wave 2 (rows 2.1 to 2.11): gateway rules, rate limits per caller, memory-only readiness, key rules, retention and restore, the index outbox, recall and list limits, one error envelope, Chinese word matching, the gate and its hook, mailed links; migrations 0020, 0021, 0022 | `2e9e3785`..`c84ca9fa` (the rows, the review fixes `b1977494`, five close-outs) | full `scripts/gate_local.sh` PASS on `c84ca9fa` (agents_debate's tracker, Wave 2) |
| 2026-11-22 | Rows 10.4 and 10.7 (the AM surface and its bilingual remainder; gate and release remainder), row 8.5 (the Workbench evidence view), rows 10.4 and 10.7 again (saved language with migration 0023; release acceptance), row 10.3 (the Workbench restyle), row 10.6 (shared store and migration 0024; the package `agents_memory`; the 500-line rule), row 9.3 (the relay frozen) | `3c25d77a`..`eb657a58` | PASS on `eb657a58` (the changelog's Evidence) |
| 2026-11-22 | Row 8.4 (the gate runs agents_debate's memory contract test), the Workbench evidence rows, the ad-contract gate step | `332e4ece`..`fbc29138` | PASS on `fbc29138` (the changelog's Evidence) |
| 2026-11-22 | The remainder of rows 10.3 and 10.6 (closes agents_debate's `NEW-069` and `NEW-070`) | `e305c85b`, `4e6b8ccd` | PASS on `4e6b8ccd` (the changelog's Evidence) |
| 2026-11-25 and 2026-11-26 | Wave K: K.M1 a still-open line as its summary with the `gap` code, K.M2 the invite emails, K.M3 a key's shape and its last use (migration 0025) | `a9c1f205`..`e6a06df8` (the rows and two review fixes) | PASS on `e6a06df8` (the handoff) |
| 2026-11-27 | The fixes of the final whole-system review: the front door's body limit, breaker, liveness route and trace id; the store's forget, purge-replay and index-race guards; migration 0026 (a citation keeps its own label); 400 on every body the parser cannot take and the 64-level depth bound; the document tool pages | `670e4911`..`917fe882` | PASS on `917fe882`, every step ([the record](../changelogs/2026-11-22-three-layer-rescue.md#final-whole-system-review-2026-11-27)) |
| 2026-11-28 | The remainder of the final review: NEW-689 traced on a real Postgres, with three Postgres tests (the issue resolved); the provenance test pins the quote's INSERT too (REM-3); the parity test no longer fails by chance on a random request id (NEW-698). No product code changed | `4a319deb`..`4a980994` (`4c41b4b7` among them is the records commit) | fast `scripts/gate_local.sh` PASS on `4a980994` in a clean environment, every step, `image` not run ([the record](../changelogs/2026-11-22-three-layer-rescue.md#final-records-2026-11-28)) |

The records commits between the rows (`9b9c5c77`, `1386a090`, `c2316e6c`, `2052ee83`,
`012e7722`, and the one that added this file) hold the changelog and the handoff of their day.

## Open issues of this half

- [`platform-image-not-built-on-the-final-tree`](../issues/2026-11-28-platform-image-not-built-on-the-final-tree.md)
  (low; the owner's Docker engine): the gate's image step has no run on `4a980994`, the branch's last commit; the
  owner restarts Docker Desktop, then runs the gate without `--fast`.
- [`workbench-browser-suite-never-run`](../issues/2026-11-27-workbench-browser-suite-never-run.md)
  (medium): the browser suite skipped by every gate run on this branch; one run with the live
  stack closes it.
- [`retention-window-skips-investigations`](../issues/2026-11-27-retention-window-skips-investigations.md)
  (medium): whether a team's retention window should delete the debates it published is the
  owner's decision.
- [`notes-forgotten-before-the-clear`](../issues/2026-11-27-notes-forgotten-before-the-clear.md)
  (low): a one-off maintenance statement, after a backup, and the owner's decision on the tags
  already in the event log.
- [`replay-after-purge-may-recreate-investigation-rows`](../issues/2026-11-27-replay-after-purge-may-recreate-investigation-rows.md)
  (low): resolved 2026-11-28 (`4a319deb`). Traced on a real Postgres: no replay reaches the
  three statements and no row comes back; three tests pin why.
- [`breaker-ignores-dead-index-and-model`](../issues/2026-11-27-breaker-ignores-dead-index-and-model.md)
  (low): the owner's decision on the breaker's scope.
- [`frozen-a2a-relay`](../issues/2026-11-22-frozen-a2a-relay.md): deferred on purpose (ruling
  B24), with the findings listed there.

## Next action

1. The owner restarts Docker Desktop, then runs the full gate from this checkout, without `--fast`
   (`GATE_AD_ROOT=<agents_debate checkout> GATE_PG_PORT=<a free port> bash scripts/gate_local.sh`):
   the fast gate passed on `4a980994` in a clean environment on 2026-11-28, and its image step is
   the one without a run (the first issue above).
2. The browser suite with the owner's live stack
   (`AM_UI_E2E=1 .venv/bin/python -m pytest -m e2e tests/ui`).
3. The owner's decisions (the retention window, the breaker's scope, the event log's tags).
4. The review of pull request #16, with agents_debate's #3 (both open since 2026-11-28, neither merged). The
   live proof's ninth clause and the live read canary (agents_debate's I-068 and its tracker) still wait on the
   owner's login.
