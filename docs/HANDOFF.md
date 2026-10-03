# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + dated plans) and
[`changelogs/`](changelogs/README.md); this file answers: what are we finishing,
where are we now, what is next, and what does done look like.

## What the team is trying to finish

**Nothing — every planned arc is COMPLETE and, as of 2026-10-03, committed and pushed.**
The team shared-memory arc (M1–M4 base 2026-09-28, follow-ups M1–M8 2026-09-29) plus the
2026-10-03 multirole review remediation (Waves 1–3, 29 findings dispositioned, all 7
confirmed Highs fixed) are landed and live-verified. Single sources of truth:
[`docs/plans/2026-09-28-team-shared-memory-followups.md`](plans/2026-09-28-team-shared-memory-followups.md)
and [`docs/review/2026-10-03-multirole-review/README.md`](review/2026-10-03-multirole-review/README.md).

## Where things stand (2026-10-03)

- **Committed and pushed.** The zero-commit invariant ended 2026-10-03 with owner sign-off
  (PM-01 RESOLVED): the whole arc since 2026-09-26 went to `origin/main` as the first commit
  after `a859ed4`. Normal commit discipline applies from here — see Constraints below.
- **Review remediation Waves 1–3 DONE.** 7/7 confirmed Highs fixed (front-door bind, XFF
  throttle bypass, CI compose gate, packaged migrations, e2e tests that couldn't fail,
  upstream ledger, repository layout), 22 Medium/Low fixed or recorded. Suites **860 passed,
  4 skipped**; `ruff check extensions tests scripts` clean (0.16.9); coverage floor 46 on a
  product-code denominator (measured 48.35%). Changelogs:
  [Wave 1](changelogs/2026-10-03-review-wave1-fixes.md) /
  [Wave 2](changelogs/2026-10-03-review-wave2-fixes.md) /
  [Wave 3](changelogs/2026-10-03-review-wave3-fixes.md).
- **Team shared-memory arc (history, 2026-09-28/29):** ALL MILESTONES DONE (M1–M8) + M9
  docs closeout — membership audit (0006), self-serve team HTTP API + invites (0007),
  `/agent` team semantics, A2A boundary proof, keyring multi-key MCP, per-team retention
  (0008), persisted CI gates. Real-user acceptance gate **86/86 ×2, residue 0** — four
  personas, documented-flow identities, real artifacts, all four surfaces. Evidence:
  [`docs/changelogs/2026-09-29-real-user-acceptance.md`](changelogs/2026-09-29-real-user-acceptance.md).
  Final four-surface matrix 17/17 — **sub-teamkey-e2e**.
- **Secrets posture:** refs scan refreshed (73 findings, scanner regression fixed);
  **provider rotation remains the one owner-gated action**
  ([`docs/issues/2026-09-04-git-history-secrets.md`](issues/2026-09-04-git-history-secrets.md)).

## What is next

**All Wave-4 rulings are made (2026-10-03) — one scheduled plan and the owner's manual
actions remain.** Per
[`docs/changelogs/2026-10-03-wave4-owner-rulings.md`](changelogs/2026-10-03-wave4-owner-rulings.md):

- **CQ-03 splits (SCHEDULED — the next engineering plan, owner's go):** target module
  layouts + bounded fix prompts for the six files >870 lines are in
  [`docs/issues/2026-10-03-modularity-target-structures.md`](issues/2026-10-03-modularity-target-structures.md).
- **Ruled 2026-10-03:** retention runs as an operator-scheduled daily job + secrets rotation
  runbook ([`docs/usage/operations.md`](usage/operations.md)); the untrusted-content contract
  is adopted ([`docs/architecture/team-shared-memory.md`](architecture/team-shared-memory.md)
  §11 + `SKILL.md`); performance budgets are out of pilot scope (revisit before GA);
  ~~PM-01~~ RESOLVED (commit `782eac1` + push; a `v0.1.0` tag was not requested — add anytime
  with `git tag v0.1.0 && git push origin v0.1.0`).
- **Small non-blocking residuals** (recorded in the umbrella): `repo.py` adopting
  `db.create_engine`, `gate_four_surface_matrix.py` DEMO_KEY rekey, fleet config world-read
  note, benchmark RuntimeWarning.

Nine review issues were filed 2026-10-03; the 7 Highs and the Critical PM-01 are ALL RESOLVED,
and every Wave-4 item is RULED — current state in
[`docs/issues/README.md`](issues/README.md). Older owner-gated records still stand:
provider key rotation
([`docs/issues/2026-09-04-git-history-secrets.md`](issues/2026-09-04-git-history-secrets.md)),
OTel span export, Pigsty `public`-table drop. (The XFF trusted-proxy carve-out was lifted by
the Wave 1 lane D fix — production proxy trust is now purely an ops config decision via
`AGENT_TRUSTED_PROXIES`, documented in `secrets.env.example` and
[`docs/usage/ragflow-live-tests.md`](usage/ragflow-live-tests.md).)

Previous arcs for history: the 17 review-low issues filed 2026-09-29 are all RESOLVED
([plan](plans/2026-10-03-review-lows-closure.md),
[changelog](changelogs/2026-10-03-review-lows-closure.md)); the two test flakes observed
mid-wave were root-caused to parallel-lane contention (11 consecutive green runs post-settle;
[`docs/plans/2026-10-03-test-flake-elimination.md`](plans/2026-10-03-test-flake-elimination.md)).

## Pointers

- Plan + execution log: [`docs/plans/2026-09-28-team-shared-memory-followups.md`](plans/2026-09-28-team-shared-memory-followups.md).
- Changelogs: [`docs/changelogs/2026-09-29-team-followups.md`](changelogs/2026-09-29-team-followups.md)
  (umbrella M1–M8) and [`docs/changelogs/2026-09-29-m8-ci-lead-gates.md`](changelogs/2026-09-29-m8-ci-lead-gates.md)
  (M8 gate detail); base build at
  [`docs/changelogs/2026-09-28-team-shared-memory.md`](changelogs/2026-09-28-team-shared-memory.md).
- Lead gate evidence: the /tmp live gates **m1 / m2 / m5 / m6** plus the
  persisted `scripts/ci/gate_*.py` trio.
- Design contract + resolved §10: [`docs/architecture/team-shared-memory.md`](architecture/team-shared-memory.md).
- Reality check before trusting any doc: [`docs/architecture/component-status.md`](architecture/component-status.md).

## Constraints and pickup rules

- Read [`AGENTS.md`](../AGENTS.md) / [`CLAUDE.md`](../CLAUDE.md) first; docs
  prose is English-only; update the nearest index with every docs change.
- Keep `ragflow/` changes minimal (local mods are ledgered in
  [`ragflow/UPSTREAM.md`](../ragflow/UPSTREAM.md)); secrets live only in the git-ignored
  root `secrets.env` (never commit or quote it).
- **Commit discipline (post-2026-10-03):** work is committed and pushed to `origin/main`.
  Commit per plan with a matching changelog entry; keep the tree deployable — CI runs the
  suites, lint, coverage floor, compose build, and the history-secret advisory scan on
  every push.
- Any citation of the final four-surface matrix must mention **sub-teamkey-e2e**.
