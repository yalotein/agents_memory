# Fix & Improve Roadmap Plan Review — 2026-06-21

Review of [`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../../plans/2026-06-17-fix-and-improve-roadmap.md).
Requested with "gstack skills" and subagents. There is no installed local skill named `gstack`; this
review used the installed Superpowers-style workflow: a tracked plan, parallel focused subagents,
findings-first reporting, line-cited evidence, and concrete team-facing corrections.

## Bottom line

The roadmap is directionally strong and captures the right problem order: secrets first, package
foundation before tests, and no stubbing absent orchestrator code. It is **not yet executable by a
professional dev team without a revision pass**.

The main gaps are:

1. **Release gates are incomplete:** P0/P0b make the repo safer to share, but P3 is the minimum
   runtime deployment gate.
2. **History-scrub assumptions are stale:** the branch/root topology must be re-audited immediately
   before rewrite.
3. **Plan mechanics are too coarse:** tasks need DRIs, PR/runbook boundaries, evidence commands,
   rollback steps, and per-task checklists.
4. **Some acceptance gates are not runnable:** bare pytest collection and A2A/vector test handling
   can pass or fail for the wrong reasons.

## Findings At A Glance

| Aspect | Findings | Highlights |
|--------|:--------:|------------|
| [security-release-gates.md](security-release-gates.md) | 8 (2 Blocker / 4 High / 2 Medium) | P3 must be a deploy gate; P0 misses Supabase internal defaults; P4 needs per-surface gating |
| [execution-readiness.md](execution-readiness.md) | 8 (2 Blocker / 3 High / 3 Medium) | not task-executable; missing DRIs; phases are too broad as PRs; no rollback |
| [build-test-tooling.md](build-test-tooling.md) | 7 (2 Blocker / 3 High / 2 Medium) | repo-root pytest gate collects vendored live-network tests; A2A skip misses live demo bug |
| [architecture-alignment.md](architecture-alignment.md) | 7 (1 Blocker / 4 High / 2 Medium) | P0b ref topology wrong/stale; P4 violates vendored boundary unless approved; docs updates not gated |

## Required Roadmap Changes Before Execution

Add these to the roadmap before handing work to implementers:

- **Gate taxonomy:** `P0/P0b = shareable repo gate`; `P3 = minimum runtime deployment gate`; `P4 =
  per-surface exposure gate`.
- **Decision log:** each open question needs a DRI, due date, default if unanswered, and blocked
  phases.
- **Work decomposition:** split P0 into smaller PRs plus a non-PR P0b runbook. Add owner/reviewer and
  file/test/doc scope for every task.
- **Evidence commands:** each "Done when" needs concrete commands and expected output, not only prose.
- **Secret scanner source:** define one scanner/sentinel source of truth used by preflight, P0b, and CI,
  without reprinting secret literals in plan prose.
- **History-scrub preflight:** enumerate every local and remote ref immediately before rewrite; group
  refs by root and decide scrub/delete/quarantine per retained ref.
- **Test scope:** add pytest config/gates that exclude vendored trees and explicitly target
  `tests` plus `extensions/testing`.
- **Architecture docs gate:** every task changing 📐/🟡/vendored status must name the exact architecture
  docs to update in the same PR.

## Subagent Review Lenses

- **Security/release gate reviewer:** P0/P0b/P3/P4 and deployment safety.
- **Build/test/tooling reviewer:** P1/P2/P5 command feasibility and CI/test gates.
- **Architecture alignment reviewer:** branch topology, vendored-code boundaries, status docs.
- **Delivery reviewer:** professional team execution mechanics, ownership, PR boundaries, rollback.

All subagents worked read-only. The main thread verified selected claims locally before synthesis,
including ref roots/counts, Docker Compose availability, hard-coded runtime paths, A2A behavior sites,
and vendored pytest collection risk.

## What Is Already Strong

- The roadmap correctly treats committed secrets as compromised and orders rotation before history
  rewrite.
- It avoids creating stubs for absent core modules just to make tests green.
- It already folds several adversarial-review corrections into the plan, including the dual MCP path
  read sites and A2A ACL priority.
- It uses clear phase ordering and records open owner decisions instead of burying them.

