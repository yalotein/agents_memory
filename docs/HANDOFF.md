# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + dated plans) and
[`changelogs/`](changelogs/README.md); this file answers: what are we finishing,
where are we now, what is next, and what does done look like.

## What we are finishing

The 0.3.0 overhaul: phases 8-13 of the
[release rescue plan](plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([plan folder](plans/2026-11-19-release-rescue/): one file per phase, 14 phases, 0.1.1 to
0.3.0), executed on branch `rescue/2026-11-19` (worktree `../am-rescue`). The rescue fixes the
2026-11-17 release candidate (`0e8de3a`), which the
[2026-11-19 review](review/2026-11-19-release-candidate-review/README.md) found not
pilot-ready. Phases 0-7 shipped 0.1.1 to 0.2.1; what is left carries the ids that were once
deferred, so no deferral issues are filed:

| Phase | Release | Scope |
|---|---|---|
| [P8](plans/2026-11-19-release-rescue/phase-8-live-acceptance.md) | 0.2.2 | one live acceptance suite (`scripts/acceptance/run.sh`) as the release oracle; the O5 defects fixed; superseded live gates retired |
| [P9](plans/2026-11-19-release-rescue/phase-9-viewer-annotations.md) | 0.2.3 | annotations inside the RAGFlow document viewer (FEAT-07 remainder) |
| [P10](plans/2026-11-19-release-rescue/phase-10-workspace-tenants.md) | 0.3.0-rc1 | one RAGFlow tenant per workspace (ARCH-02) |
| [P11](plans/2026-11-19-release-rescue/phase-11-workspace-datasets.md) | 0.3.0-rc2 | several datasets per workspace (ARCH-09) |
| [P12](plans/2026-11-19-release-rescue/phase-12-rls.md) | 0.3.0-rc3 | row-level security as defense in depth (SECU-10) |
| [P13](plans/2026-11-19-release-rescue/phase-13-release-0.3.0.md) | 0.3.0 | remove the 0.2 aliases ([ticket](issues/2026-11-20-remove-0.2-aliases.md)), rename the platform package (CODE-10), ship 0.3.0 |

From 0.2.2 on, every tag also needs two consecutive acceptance passes with residue 0
(owner decision 18).

## Where things stand

**0.2.2 (Phase 8, live acceptance): done 2026-11-20** on `rescue/2026-11-19`, `v0.2.2` tagged
locally. The acceptance suite `scripts/acceptance/run.sh` is the release oracle and the
superseded live gates are retired. Evidence and the acceptance run ids:
[Phase 8 closed](changelogs/2026-11-20-rescue-p8.md) and
[live acceptance 0.2.2](changelogs/2026-11-20-live-acceptance-0.2.2.md). The owner ticks the
`### 0.2.2` block of the [release gate record](plans/2026-11-17-github-refresh.md#022) and fills
`A2A_WEB_KEY`, `AM_ACCEPT_LLM_MODEL`, a loopback `RAGFLOW_BASE_URL` and the OpenRouter
`OPENAI_BASE_URL` in `secrets.env` before the next suite run.

**0.2.1 (Phase 7, remaining structure and docs truth): done 2026-11-20** on
`rescue/2026-11-19`, `v0.2.1` tagged locally. Evidence:
[Phase 7 closed](changelogs/2026-11-20-rescue-p7.md) and the
[0.2.1 closure](changelogs/2026-11-20-release-rescue-closure.md).
Phase 7 deleted the `extensions/a2a/` placeholder and `auto_commit.py`, moved the RAGFlow QA
support module under `tests/`, added a 500-line size guard enforced by
`tests/test_repository_layout.py`, closed the modularity record, generated the tool-surface
parity matrix from the verb registry and doc-tested every documented `am` example and tool name.

| Phase | Release | Result | Evidence |
|---|---|---|---|
| 0 | 0.1.1 | done, `v0.1.1` tagged locally | [Phase 0 closed](changelogs/2026-11-20-rescue-p0.md) |
| 1 | 0.1.2 | exit passed, `v0.1.2` tagged locally | [Phase 1 closed](changelogs/2026-11-20-rescue-p1.md) |
| 2 | internal | done | [Phase 2 closed](changelogs/2026-11-20-rescue-p2.md) |
| 3 | 0.1.3 | done, `v0.1.3` tagged locally | [Phase 3 closed](changelogs/2026-11-20-rescue-p3.md) |
| 4 | 0.2.0-rc1 | done, `v0.2.0-rc1` tagged locally | [Phase 4 closed](changelogs/2026-11-20-rescue-p4.md) |
| 5 | 0.2.0-rc2 | done, `v0.2.0-rc2` tagged locally | [Phase 5 closed](changelogs/2026-11-20-rescue-p5.md) |
| 6 | 0.2.0 | done, `v0.2.0` tagged locally | [Phase 6 closed](changelogs/2026-11-20-rescue-p6.md) |
| 7 | 0.2.1 | done, `v0.2.1` tagged locally | [Phase 7 closed](changelogs/2026-11-20-rescue-p7.md) |
| 8 | 0.2.2 | done, `v0.2.2` tagged locally | [Phase 8 closed](changelogs/2026-11-20-rescue-p8.md) |

- **Gate:** there is no hosted CI (owner decision 4); `bash scripts/gate_local.sh` is the gate
  ([how it works](architecture/testing-and-development.md#local-gate)). Its full run on
  `2bf7366`, the Phase 7 head, printed `result: PASS` (mode full, dirty=no): unit 811,
  memory-gates 828, platform-db 805, e2e 11, js 13 files, image PASS. The summary block is in the
  [closure changelog](changelogs/2026-11-20-release-rescue-closure.md#open-items) and
  [Phase 7 closed](changelogs/2026-11-20-rescue-p7.md#gate).
- **Gates run for 0.2.1:** ruff, the tracked secret scan, collection, the unit run with the
  coverage floor, the real-Postgres memory gates, the platform DB and e2e suites, `node --check`
  on the Workbench JS and the image build on a clean clone (all inside the gate), plus the
  Phase 7 targeted tests (`test_repository_layout.py`, `test_docs_cli_examples.py`,
  `test_surface_parity.py`).
- **Owner actions that remain:**
  - Rotate the RAGFlow service API key (P0-10, owner decision 2) on every host that ran
    `0e8de3a`, before deploying any rescue release there
    ([runbook](usage/platform-deployment.md#rotate-the-ragflow-service-key)). Not completed or
    waived yet; record the result in the
    [release gate record](plans/2026-11-17-github-refresh.md#release-gate-record) or a waiver in
    [`issues/2026-09-04-git-history-secrets.md`](issues/2026-09-04-git-history-secrets.md).
  - Tick the `### 0.1.2` and `### 0.2.0` blocks of the
    [release gate record](plans/2026-11-17-github-refresh.md#release-gate-record) and push the
    local tags (`v0.1.1` to `v0.2.1`).
  - Publish the `demo-2026-11-17` release with the six media files before the squash merge.
- **Local setup:** `secrets.env` uses the annotated
  [`secrets.env.example`](../secrets.env.example). Provider key runbooks (DashScope,
  OpenRouter) are in [`usage/keys/`](usage/keys/README.md).

## Next action

Phase 9, annotations inside the RAGFlow document viewer (0.2.3). Start with the first task of
[the Phase 9 file](plans/2026-11-19-release-rescue/phase-9-viewer-annotations.md). Every tag from
0.2.2 on needs two consecutive passes of `bash scripts/acceptance/run.sh --fleet up --require all`
with residue 0 ([how](usage/acceptance.md)).
Open low issues:
[member mode dataset settings leftovers](issues/2026-11-20-member-mode-dataset-settings.md).

## Done means

Phase 9 is done when its
[exit check](plans/2026-11-19-release-rescue/phase-9-viewer-annotations.md) passes:

- the viewer annotation jest suites, `oxlint` and `tsc` are clean, and the built web bundle holds
  the annotation panel;
- the gateway identity, viewer flag and vendored-ledger tests pass with no skips, and the three
  vendored previewers change by 24 lines or fewer;
- the browser e2e covers PDF create and reload, text re-anchor, the delete rules and the zh path;
- **two consecutive full acceptance passes** (`scripts/acceptance/run.sh --fleet up --require
  all`): 8/8 scenarios, residue 0;
- the owner ticks the `### 0.2.3` gate block and tags `v0.2.3`.

## History up to 2026-10-03

On 2026-10-03 every planned arc of that time (team shared memory M1-M8, the multirole review
remediation Waves 1-3, the Wave-4 owner rulings) was recorded as complete and pushed to
`origin/main` (`6860470`). The 2026-11-19 review later found the 2026-11-17 release candidate
not pilot-ready, which is why the rescue above exists. The sections below are kept as history;
sources:
[`plans/2026-09-28-team-shared-memory-followups.md`](plans/2026-09-28-team-shared-memory-followups.md),
[`review/2026-10-03-multirole-review/README.md`](review/2026-10-03-multirole-review/README.md),
[`changelogs/2026-10-03-wave4-owner-rulings.md`](changelogs/2026-10-03-wave4-owner-rulings.md).

### Where things stood (2026-10-03)

- **Committed and pushed.** The zero-commit invariant ended 2026-10-03 with owner sign-off
  (PM-01 RESOLVED): the whole arc since 2026-09-26 landed on `origin/main` as `782eac1`
  (the first commit after `a859ed4`), and the Wave-4 owner rulings followed as `6860470` —
  the current HEAD, work tree clean. Normal commit discipline applies from here — see
  Constraints below.
- **Review remediation Waves 1–3 DONE.** 7/7 confirmed Highs fixed (front-door bind, XFF
  throttle bypass, CI compose gate, packaged migrations, e2e tests that couldn't fail,
  upstream ledger, repository layout), 22 Medium/Low fixed or recorded. Changelogs:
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

### What was next (2026-10-03)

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
  `db.create_engine`, the M4 four-surface gate DEMO_KEY rekey (gate retired in 0.2.2), fleet config world-read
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
- **Commit discipline:** commit per plan task with a matching changelog entry at each
  milestone; keep the tree deployable. There is no hosted CI: run `bash scripts/gate_local.sh`
  (lint, secret scan, suites, coverage floor, real-Postgres gates, image build) before a phase
  merges or a tag is cut.
- Any citation of the final four-surface matrix must mention **sub-teamkey-e2e**.
