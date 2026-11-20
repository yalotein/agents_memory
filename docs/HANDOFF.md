# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + dated plans) and
[`changelogs/`](changelogs/README.md); this file answers: what are we finishing,
where are we now, what is next, and what does done look like.

## What we are finishing

The [release rescue plan](plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([plan folder](plans/2026-11-19-release-rescue/): one file per phase, 14 phases, 0.1.1 to
0.3.0), executed on branch `rescue/2026-11-19` (worktree `../am-rescue`). It fixes the
2026-11-17 release candidate (`0e8de3a`), which the
[2026-11-19 review](review/2026-11-19-release-candidate-review/README.md) found not
pilot-ready.

- **Phase 0 (0.1.1 security hotfix): done 2026-11-20**, tagged `v0.1.1` locally (not pushed).
  The gateway denies every RAGFlow route outside its allowlist, membership is checked live on
  every gateway and platform HTTP request, and removing a member revokes their team keys
  (migration 0011). Evidence: [Phase 0 closed](changelogs/2026-11-20-rescue-p0.md); operator
  notes: [hotfix changelog](changelogs/2026-11-19-gateway-deny-by-default.md). Before deploying
  0.1.1 to any host that ran `0e8de3a`, the owner rotates the RAGFlow service API key
  ([runbook](usage/platform-deployment.md#rotate-the-ragflow-service-key)) and applies 0011.
- **Phase 1 (0.1.2): exit passed 2026-11-20**, tagged `v0.1.2` locally on the records commit `e23c955` with the owner's release-record ticks still pending. There is no hosted CI any more
  (owner decision 4): `bash scripts/gate_local.sh` is the gate
  ([how it works](architecture/testing-and-development.md#local-gate)); its full run on
  `f4535eb` printed `result: PASS` (mode full, dirty=no). Records:
  [Phase 1 changelog](changelogs/2026-11-19-ci-green-and-test-honesty.md),
  [exit record](changelogs/2026-11-20-rescue-p1.md).
- **Phase 2 (internal structure splits): done 2026-11-20.** `server.py`, `repo.py`, `cli.py`
  (now the `extensions/memory/cli/` package), `rate_limit.py` and `tracing.py` were split under
  500 lines as pure moves, with one membership check and the repo engine built by
  `db.create_engine`; tools/list and `am --help` are identical. Full `scripts/gate_local.sh` PASS
  on `d8aae43`. Evidence: [Phase 2 closed](changelogs/2026-11-20-rescue-p2.md).
- **Phase 3 (0.1.3 domain and data model): done 2026-11-20**, tagged `v0.1.3` locally (not
  pushed). Workspaces resolve RAGFlow datasets by stored id (0012), memory projections live in a
  hidden memory dataset (run `move_projections` on upgrade), annotations are owned by Postgres,
  one moderation rule, leave/transfer/invite expiry (0013), safe retention defaults, archive then
  purge, native accounts with invite-only sign-up (0014), a mail adapter and one provisioning
  script. Full `scripts/gate_local.sh` PASS on `c13faf3`. Evidence:
  [Phase 3 closed](changelogs/2026-11-20-rescue-p3.md); operator notes:
  [0.1.3 changelog](changelogs/2026-11-20-0.1.3-domain-data.md) and
  [upgrading to 0.1.3](usage/operations.md#upgrading-to-013).
- **Phase 4 (0.2.0-rc1 interface v1 with aliases): done 2026-11-20**, tagged `v0.2.0-rc1`
  locally (not pushed). One verb registry and one bilingual error catalog drive MCP (26 tools, no
  credential arguments, 12 retired names as warned aliases), HTTP `/am/v1` (old root routes are
  aliases with `Deprecation` and `Link` headers), the `am` noun-verb CLI with profiles and
  confirmation, and the Skill, now `extensions/claude-code-skills/agents-memory/`. Full
  `scripts/gate_local.sh` PASS on `e1d92b1`. Evidence:
  [Phase 4 closed](changelogs/2026-11-20-rescue-p4.md); operator notes:
  [0.2.0-rc1 changelog](changelogs/2026-11-20-interface-v1-rc1.md) and
  [upgrading to 0.2.0-rc1](usage/operations.md#upgrading-to-020-rc1).
- **Phase 5 (0.2.0-rc2 human surfaces): done 2026-11-20**, tagged `v0.2.0-rc2` locally (not
  pushed). Gateway sessions live in Postgres (migration 0015) with sealed credentials and never
  mint a key; the external identity provider is gone; the Workbench is six bilingual task screens with
  one guide, two-way language sync and a RAGFlow workspace chip. Platform rate limits follow
  `RATE_LIMIT_*` env (all Workbench traffic shares the gateway's address). Full
  `scripts/gate_local.sh` PASS on `4ca71fa`. Evidence:
  [Phase 5 closed](changelogs/2026-11-20-rescue-p5.md); operator notes:
  [0.2.0-rc2 changelog](changelogs/2026-11-20-human-surfaces.md) and
  [upgrading to 0.2.0-rc2](usage/operations.md#upgrading-to-020-rc2).
- **Phase 6 (0.2.0 ops and release): done 2026-11-20**, tagged `v0.2.0` locally (not
  pushed). Deploy preflight and `create-user`, loopback-bound vendored RAGFlow with a tracked
  `.env.example`, a complete vendored ledger with per-file notices, an all-teams compose
  retention job, MCP over authenticated streamable HTTP at `/am/v1/mcp/`, credential-free gateway
  decision logs and per-browser rate limits, demo media out of git. Exit checks 1-9 passed on a
  compose stack from a fresh clone; full `scripts/gate_local.sh` PASS on `1ed13e4`. Evidence:
  [Phase 6 closed](changelogs/2026-11-20-rescue-p6.md); operator notes:
  [0.2.0 changelog](changelogs/2026-11-20-interface-contract-0.2.0.md) and
  [upgrading to 0.2.0](usage/upgrading-to-0.2.md). Owner: publish the `demo-2026-11-17`
  release before the squash merge, and tick the `### 0.2.0` gate block.
- **Local setup:** `secrets.env` uses the annotated
  [`secrets.env.example`](../secrets.env.example). Provider key runbooks (DashScope,
  OpenRouter) are in [`usage/keys/`](usage/keys/README.md).

## Open gate

The 0.1.2 release gate: the
[release gate record](plans/2026-11-17-github-refresh.md#release-gate-record). It needs a full
`bash scripts/gate_local.sh` run with `mode: full`, `dirty=no`, `result: PASS` and
`commit` equal to the tagged sha, plus the owner's ticks for key rotation (or a waiver in
[`issues/2026-09-04-git-history-secrets.md`](issues/2026-09-04-git-history-secrets.md)),
repository visibility, `.github/workflows/` absent, and approval. The last full run (on
`f4535eb`, the Phase 1 code head) passed; after the owner ticks, rerun it on the sha to be
tagged and tag `v0.1.2`.

The 0.2.0 gate is the `### 0.2.0` block of the same record: the dev worker pasted the exit
checks and the gate summary; the owner ticks it, publishes the `demo-2026-11-17` release and
pushes `v0.2.0`.

## Next action

The first unchecked task in Phase 7:
[P7-1, folder hygiene, size guard and modularity record closed](plans/2026-11-19-release-rescue/phase-7-structure-docs.md#task-p7-1-folder-hygiene-size-guard-and-modularity-record-closed).
Open low issues:
[member mode dataset settings leftovers](issues/2026-11-20-member-mode-dataset-settings.md).

## Done means

- Reproductions 1-4 of the
  [review](review/2026-11-19-release-candidate-review/README.md#bugs-reproduced-by-running-the-code)
  fail live (403 or 401/404, never `code 0` or 200).
- The full local gate is green: `bash scripts/gate_local.sh` prints `result: PASS` with
  `mode: full` and `dirty=no` on the release commit.
- The [release gate record](plans/2026-11-17-github-refresh.md#release-gate-record) is complete.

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
- **Commit discipline:** commit per plan task with a matching changelog entry at each
  milestone; keep the tree deployable. There is no hosted CI: run `bash scripts/gate_local.sh`
  (lint, secret scan, suites, coverage floor, real-Postgres gates, image build) before a phase
  merges or a tag is cut.
- Any citation of the final four-surface matrix must mention **sub-teamkey-e2e**.
