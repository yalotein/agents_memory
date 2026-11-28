# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + dated plans) and
[`changelogs/`](changelogs/README.md); this file answers: what are we finishing,
where are we now, what is next, and what does done look like.

## Finishing

**The three-layer rescue (2026-11-21 onward).** Branch `rescue/2026-11-21-memory-hardening`, pushed on
2026-11-28 and open in [pull request #16](https://github.com/yalotein/agents_memory/pull/16) against `main`, awaiting the owner's review (not merged):
agents_memory as the memory layer and identity provider
of agents_debate. Done: Wave 2, Wave 8 and rows 8.5, 9.3, 10.3, 10.4, 10.6, 10.7, then the
remainder of rows 10.3 and 10.6 (`e305c85b`, `4e6b8ccd`: `repo_reads.py` at 500 lines gives its
provenance reads to the new `repo_provenance.py`; `formatDate` is guarded and all six Workbench
date sites are covered; closes agents_debate's NEW-069 and NEW-070)
([record](changelogs/2026-11-22-three-layer-rescue.md)); full gate PASS on `4e6b8ccd` (unit
1144, memory-gates 12, platform-db 1187, e2e 14, restore 24 migrations, ad-contract 8 passed,
coverage 90%, js 8 passed, image PASS); then wave K (`a9c1f205` to `e6a06df8`, 2026-11-26: a
recalled line's note as a `gap` code beside the line, the invite emails, a key's shape and its
last use with migration 0025;
[record](changelogs/2026-11-22-three-layer-rescue.md#wave-k-2026-11-26)), full gate PASS on
`e6a06df8` in the wave's first run (the coordinator's run; its counts are in the changelog's Evidence section
since 2026-11-27). Then the
final whole-system review (2026-11-27; agents_debate's goal condition 6): its agents_memory fixes were
made on the lane branch `rescue/final-review` and cherry-picked onto this branch as `670e4911`..`917fe882`
(15 commits, each the same patch as its source;
[record](changelogs/2026-11-22-three-layer-rescue.md#final-whole-system-review-2026-11-27)), among them
migration 0026 (`claim_provenance.source_label`, `3ef13fb6`) and the depth bound of the two 16 MiB doors
(`agents_memory/memory/json_body.py`, `75abe092`); the coordinator's full gate on `917fe882` passed every
step (unit 1266 passed, memory-gates 12, platform-db 1283, e2e 14, restore 26 migrations, ad-contract 11
passed, coverage 90%, js 8 passed, image PASS).
Then the review's remainder (2026-11-28): `4a319deb` traced on a real Postgres that a replay under the key of a
purged finding, ruled-out line or provenance row writes nothing, and three Postgres tests pin why
(`agents_memory/memory/test_replay_after_purge.py`; agents_debate's NEW-689 is not a defect of the product, and
its issue is resolved), with its records (`4c41b4b7`); `1c74a5bf` makes the provenance test pin the quote's INSERT
too (REM-3); `4a980994` keeps the parity test from failing by chance on a random request id (NEW-698). No product
source changed after `917fe882`. In a clean environment the fast gate passed every step on `4a980994` on
2026-11-28 (unit 1266 passed, memory-gates 1218 passed and the rehearsal 12, platform-db 1283, e2e 14 passed with
the four browser suites among its 32 skips, restore 26 migrations, ad-contract 11 passed, coverage 90%, js 8
passed); its image step does not run in `--fast`, and could not be run: Docker Desktop's engine does not answer
on the host that ran the gate
([the record](changelogs/2026-11-22-three-layer-rescue.md#final-records-2026-11-28)). The final records of the
rescue, with the goal's seven conditions and every owner item with its command, are in agents_debate
(`docs/changelogs/2026-11-28-rescue-final-state.md` on `review/2026-11-21-three-layer-review`).
agents_debate reads and writes memory only through this platform's HTTP front door; its contract
test runs in this gate (step `ad-contract`, from `GATE_AD_ROOT`) whenever an agents_debate
checkout with a `.venv` and a container runtime are present; without them the result is
`INCOMPLETE`, unless `GATE_AD_ROOT=none` opts the host out. agents_debate needs this platform at
`3ef13fb6` or later on this branch (deploy it first): a labelled source attaches to the finding of
its label (migration 0026), and an older platform down to `a9c1f205` matches a source by its text; `recall_investigation` has taken
`narrative` since `073737f0` and `with_items` since row 10.4 (`8ff43c44`); since `a9c1f205`
(wave K, row K.M1) a still-open line is its summary alone and why it is open is the `gap` code
beside it. agents_debate's handshake requires the argument: against a platform without it every
memory call fails closed with `MEMORY_CONTRACT_MISMATCH`. The plan and its findings register live
in agents_debate (`docs/plans/2026-11-21-three-layer-rescue/`); this repository's half of the plan is
[the plan file](plans/2026-11-21-three-layer-rescue.md) since 2026-11-27.

**Before that:** 0.3.1 is released. On 2026-11-21 the branch `rescue/2026-11-19` and the tags `v0.1.1` to
`v0.3.1` were pushed and merged into `main` (pull requests #3 to #13), the `demo-2026-11-17`
release was published, and the release records were ticked with a service-key waiver. The old
keys in git history were checked and waived: none of them works any more
([issue](issues/2026-09-04-git-history-secrets.md#resolution-2026-11-21)). The
[release rescue plan](plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([plan folder](plans/2026-11-19-release-rescue/): 14 phases, 0.1.1 to 0.3.0) is Done on branch
`rescue/2026-11-19` (worktree `../am-rescue`). It fixed the 2026-11-17 release candidate
(`0e8de3a`) that the [2026-11-19 review](review/2026-11-19-release-candidate-review/README.md)
found not pilot-ready: 204 of 204 findings mapped, 0 deferred.

The repo root tidy-up was merged as pull request #15 on 2026-11-21: [record](changelogs/2026-11-21-root-layout.md).

## Where things stand

**0.3.1** (`pyproject.toml` 0.3.1): the post-release closure of 0.3.0 (R1-R8 and one review fix;
no migration). Record: [release 0.3.1](changelogs/2026-11-21-release-0.3.1.md); operator steps:
[from 0.3.0 to 0.3.1](usage/upgrading-to-0.3.md#from-030-to-031). **0.3.0**: Phases 9-13 shipped as
one release (owner decision 23), with no 0.2.3 or 0.3.0-rc tags. Record:
[release 0.3.0](changelogs/2026-11-20-release-0.3.0.md); operator steps:
[upgrading to 0.3.0](usage/upgrading-to-0.3.md).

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
| 9-13 | 0.3.0 | done, `v0.3.0` tagged locally | [release 0.3.0](changelogs/2026-11-20-release-0.3.0.md) |
| R1-R8 | 0.3.1 | done, `v0.3.1` tagged locally | [release 0.3.1](changelogs/2026-11-21-release-0.3.1.md) |

- **Gate:** there is no hosted CI (owner decision 4); `bash scripts/gate_local.sh` (full mode)
  is the gate ([how it works](architecture/testing-and-development.md#local-gate)), and every
  tag also needs two consecutive passes of `bash scripts/acceptance/run.sh --fleet up --require
  all` with residue 0 ([how](usage/acceptance.md)). **0.3.0 release exit (2026-11-21):** full
  gate `result: PASS` on `89b3d9b` (dirty=no) and two consecutive acceptance passes on it,
  `20261121T031321Z-4010c8f06f2a` and `20261121T032054Z-bcaf6911f274` (10/10, residue 0, 8/20
  model calls, about 22.4k/80k tokens, redaction ok); tenant status `legacy 0`, `failed 0`. Both
  are pasted into the `### 0.3.0` block of the
  [release gate record](plans/2026-11-17-github-refresh.md#030); `v0.3.0` is tagged locally on
  the records commit. **0.3.1 (2026-11-21):** full gate `result: PASS` on `aa1692f` (dirty=no)
  and, after three runs that failed on provider timeouts, two consecutive acceptance passes on it,
  `20261121T050353Z-1a77f93f5182` and `20261121T050905Z-9ad57df30a9f` (10/10, residue 0, 8/20
  model calls, redaction ok), pasted into the
  [`### 0.3.1` block](plans/2026-11-17-github-refresh.md#031); `v0.3.1` is tagged locally on the
  records commit. Acceptance runs from this host are flaky on embedding-provider latency
  ([issue](issues/2026-11-21-acceptance-provider-latency.md)): re-run until two consecutive
  passes.
- **Owner actions that remain:**
  - Review the upgrade notes of 0.1.2 to 0.3.1. (The tags were pushed, the release records ticked, the
    service-key waiver recorded and the `demo-2026-11-17` release published on 2026-11-21, as the
    Finishing section and the issue index say; they are no longer listed here.)
- **Local setup:** `secrets.env` uses the annotated
  [`config/secrets.env.example`](../config/secrets.env.example). Provider key runbooks (DashScope,
  OpenRouter) are in [`usage/keys/`](usage/keys/README.md).

## Next

**What the owner still provides for the three-layer rescue, in order:** Docker Desktop's engine restarted, then
the full gate from this checkout without `--fast`
(`GATE_AD_ROOT=<agents_debate checkout> GATE_PG_PORT=<a free port> bash scripts/gate_local.sh`; `image` must
print PASS); the live stack up (the gateway and the platform, with RAGFlow for the viewer module), then
`AM_UI_E2E=1 .venv/bin/python -m pytest -m e2e tests/ui`, its counts and date recorded in the rescue changelog;
and three decisions, on the breaker's scope, the retention window's reach and the tags of notes forgotten before
the clear. The debater's login that agents_debate's live proof and its read canary wait on is the owner's too
(its row I-068).

Open issues ([index](issues/README.md)):

- [`platform-image-not-built-on-the-final-tree`](issues/2026-11-28-platform-image-not-built-on-the-final-tree.md)
  (low, the owner's Docker engine): the gate's image step has no run on `4a980994`, the branch's last commit; no
  product source changed since the last image that passed (`917fe882`); one run of the full gate closes it.
- [`acceptance-provider-latency`](issues/2026-11-21-acceptance-provider-latency.md) (low): the
  product retry is done (R5); acceptance still fails on slow embedding-provider calls from the dev
  host (3 of 5 runs in 0.3.1), so a stable provider route remains. It also records an unexplained
  `assistant.llm.retrieval` miss to inspect next time.
- [`workbench-browser-suite-never-run`](issues/2026-11-27-workbench-browser-suite-never-run.md) (medium): the
  four `tests/ui` modules skip without `AM_UI_E2E=1`, and no record shows them run against the restyle and
  the later pages; one run on the final tree with the live stack closes it. Dated 2026-11-28: the fast gate on
  `4a980994` in a clean environment skipped the four suites too; the run waits on the owner's live stack.
- [`retention-window-skips-investigations`](issues/2026-11-27-retention-window-skips-investigations.md) (medium):
  a team's retention window does not reach a published debate; whether it should is the owner's decision.
- [`notes-forgotten-before-the-clear`](issues/2026-11-27-notes-forgotten-before-the-clear.md) (low): a one-off
  maintenance statement, after a backup, and the owner's decision on the tags already in the event log.
- [`replay-after-purge-may-recreate-investigation-rows`](issues/2026-11-27-replay-after-purge-may-recreate-investigation-rows.md)
  (low): resolved 2026-11-28. Traced on a real Postgres: no replay reaches the three statements
  and no row comes back (the purge keeps the event, so a replay is not a create); three tests
  pin why (`4a319deb`).
- [`breaker-ignores-dead-index-and-model`](issues/2026-11-27-breaker-ignores-dead-index-and-model.md) (low, the
  owner's decision): a dead RAGFlow or model provider closes no route.
- [`frozen-a2a-relay`](issues/2026-11-22-frozen-a2a-relay.md) (deferred on purpose): the private relay and the
  demo fleet.
- [Multirole review umbrella](issues/2026-10-03-multirole-review-followups.md) (small non-blocking residuals).

## Done looks like

The [Phase 13 exit check](plans/2026-11-19-release-rescue/phase-13-release-0.3.0.md) passes:

- every alias is gone (`grep` for `Deprecation`, `DEPRECATED_NAME` and `IGNORED_ARGUMENT` under
  `agents_memory/` prints nothing; `tests/test_aliases_removed.py` passes);
- the package moved with no facade (no live reference to the old package path outside historical
  records) and the node ids, route tables, 26 MCP tools and `am --help` are unchanged by the move;
- `am --version` prints `am 0.3.0 (<short sha>)` (0.3.1 since the closure release);
- ruff, `pytest -m "not e2e"` and `scripts/ci/run_memory_gates.sh` are green, and
  `scripts/gate_local.sh` prints `result: PASS` (mode full, dirty=no) on the tagged commit;
- two consecutive `run.sh --fleet up --require all` passes: 10/10 scenarios, residue 0;
- the owner has ticked the `### 0.3.0` block and pushed `v0.3.0` (tagged locally on the
  release-exit records commit).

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
`AGENT_TRUSTED_PROXIES`, documented in `config/secrets.env.example` and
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
