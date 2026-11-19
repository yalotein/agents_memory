# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + dated plans) and
[`changelogs/`](changelogs/README.md); this file answers: what are we finishing,
where are we now, what is next, and what does done look like.

## Current state (2026-11-20). Read this first; the sections below are history up to 2026-10-03

- **Rescue in progress** on branch `rescue/2026-11-19` (worktree `../am-rescue`), following the
  [rescue plan](plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md) (14 phases,
  0.1.1 to 0.3.0). It fixes the 2026-11-17 release candidate (`0e8de3a`), which the
  [review](review/2026-11-19-release-candidate-review/README.md) found not pilot-ready.
- **Phase 0 (0.1.1 security hotfix) is done** and tagged `v0.1.1` locally (not pushed). The
  gateway now denies every RAGFlow route outside its allowlist, membership is checked live on
  every gateway and platform HTTP request, and removing a member revokes their team keys
  (migration 0011). Evidence: [2026-11-20 Rescue Phase 0 closed](changelogs/2026-11-20-rescue-p0.md);
  operator notes: [hotfix changelog](changelogs/2026-11-19-gateway-deny-by-default.md).
- **Before deploying 0.1.1** to any host that ran `0e8de3a`, the owner rotates the RAGFlow
  service API key ([runbook](usage/platform-deployment.md#rotate-the-ragflow-service-key)) and
  applies migration 0011.
- **Next:** Phase 1 (0.1.2): `scripts/gate_local.sh` replaces CI, honest gates. Open low issue:
  [member mode dataset settings leftovers](issues/2026-11-20-member-mode-dataset-settings.md).
- **Local setup:** `secrets.env` uses the annotated
  [`secrets.env.example`](../secrets.env.example). Provider key runbooks (DashScope,
  OpenRouter) are in [`usage/keys/`](usage/keys/README.md).

## What the team is trying to finish

**Nothing — every planned arc is COMPLETE, RULED, and pushed to `origin/main` (HEAD
`6860470`, 2026-10-03).** The team shared-memory arc (M1–M4 base 2026-09-28, follow-ups
M1–M8 2026-09-29), the 2026-10-03 multirole review remediation (Waves 1–3, 29 findings
dispositioned, all 7 confirmed Highs fixed), and the Wave-4 owner rulings (2026-10-03:
retention scheduling, secrets rotation runbook, untrusted-content contract, performance
scope, CQ-03 scheduling) are landed, live-verified, and recorded. Single sources of truth:
[`docs/plans/2026-09-28-team-shared-memory-followups.md`](plans/2026-09-28-team-shared-memory-followups.md),
[`docs/review/2026-10-03-multirole-review/README.md`](review/2026-10-03-multirole-review/README.md),
and [`docs/changelogs/2026-10-03-wave4-owner-rulings.md`](changelogs/2026-10-03-wave4-owner-rulings.md).

## Where things stand (2026-10-03)

- **Committed and pushed.** The zero-commit invariant ended 2026-10-03 with owner sign-off
  (PM-01 RESOLVED): the whole arc since 2026-09-26 landed on `origin/main` as `782eac1`
  (the first commit after `a859ed4`), and the Wave-4 owner rulings followed as `6860470` —
  the current HEAD, work tree clean. Normal commit discipline applies from here — see
  Constraints below.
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

- Review report + remediation plan:
  [`docs/review/2026-10-03-multirole-review/README.md`](review/2026-10-03-multirole-review/README.md)
  (10 role reports + findings register) and
  [`docs/review/2026-10-03-multirole-review/40-remediation-plan.md`](review/2026-10-03-multirole-review/40-remediation-plan.md).
- Remediation execution: wave changelogs
  [Wave 1](changelogs/2026-10-03-review-wave1-fixes.md) /
  [Wave 2](changelogs/2026-10-03-review-wave2-fixes.md) /
  [Wave 3](changelogs/2026-10-03-review-wave3-fixes.md) (plans of the same name live under
  `docs/plans/`), plus the Wave-4 rulings changelog
  [`docs/changelogs/2026-10-03-wave4-owner-rulings.md`](changelogs/2026-10-03-wave4-owner-rulings.md).
- Operator docs: [`docs/usage/operations.md`](usage/operations.md) — retention scheduling
  (operator cron) + provider-key rotation runbook.
- Team shared-memory arc (history): plan + execution log
  [`docs/plans/2026-09-28-team-shared-memory-followups.md`](plans/2026-09-28-team-shared-memory-followups.md),
  umbrella changelog
  [`docs/changelogs/2026-09-29-team-followups.md`](changelogs/2026-09-29-team-followups.md);
  design contract incl. §11 untrusted-content contract:
  [`docs/architecture/team-shared-memory.md`](architecture/team-shared-memory.md).
- Live gates: the persisted `scripts/ci/gate_*.py` five (four-surface matrix, real-user
  scenarios, team corpus, corpus retention, team-shared reads). The /tmp gate evidence from
  2026-09 is ephemeral — rerun the scripts for current proof.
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
