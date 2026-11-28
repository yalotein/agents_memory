# Plans

## Active

- [2026-11-21-three-layer-rescue.md](2026-11-21-three-layer-rescue.md) — this repository's half of the three-layer rescue: every row done on its branch, pushed on 2026-11-28 and open in pull request #16, awaiting the owner's review (not merged)
- [2026-11-17-github-refresh.md](2026-11-17-github-refresh.md) — release branch audit; holds the release gate record

Every non-trivial piece of work gets a **plan file** here, and that same file is where its
**execution is tracked**. This is a hard convention for both humans and agents (it is also stated in
[`/CLAUDE.md`](../../CLAUDE.md) and [`/AGENTS.md`](../../AGENTS.md)).

## The rule

1. **Before starting** a multi-step task, write (or copy) the plan to:

   ```
   docs/plans/YYYY-MM-DD-<short-kebab-name>.md
   ```

   - `YYYY-MM-DD` = the date you start the plan (e.g. `2026-06-17`).
   - `<short-kebab-name>` = a few words, kebab-case (e.g. `vendor-langchain-orchestrator`).
   - If you were given a plan (e.g. from plan mode or a chat), **copy it verbatim into this file**
     first, then work from the file.

2. **While executing**, keep the file's **Execution Log / checklist up to date** in the same change
   set as the work — check off steps, note what changed, record deviations and blockers. The plan
   file is the durable record of *what was done*, not just *what was intended*.

3. **When done**, set the plan's status to `Done` and add a short outcome summary.

Start from [`TEMPLATE.md`](TEMPLATE.md).

## Why

- The plan and its progress live together, so anyone (or any future agent) can pick up mid-task.
- It keeps `CLAUDE.md`/`AGENTS.md` thin: the durable, evolving record is here, not in agent
  instructions or scattered across commits.
- It pairs with [`../architecture/`](../architecture/), which documents *how the system is*; plans
  document *what we're changing and how it went*.

## Conventions

- One plan per file (or per folder once tracked). Don't reuse an old plan for new work —
  create a new dated one.
- **Shape:** a simple/untracked plan is a flat file `YYYY-MM-DD-<slug>.md`. Once a
  `*.track.yaml` tracker exists (via the progressive-development `track.py`), the plan owns
  a folder: `docs/plans/<slug>/<slug>.md` + `<slug>.track.yaml` + `<slug>.track.history.jsonl`
  — every file repeats the slug so a filename search finds it. The tracker owns per-step
  execution state; this README owns cross-task status; the plan file owns scope and decisions.
- Cross-link related architecture docs (e.g. `[orchestrator](../architecture/orchestrator.md)`) and
  related plans (`[[2026-06-17-other-plan]]`).
- When a plan changes a 📐/🟡 component, update its status in
  [`../architecture/component-status.md`](../architecture/component-status.md) as part of the work.
- Keep secrets out of plan files.

## Task board

Concurrent work is allowed; each in_progress row needs an owner, dependencies, and a current
next action. The detailed plan owns the rest.

| Plan | Status | Owner | Depends on | Next action |
|---|---|---|---|---|
| [`2026-11-21-three-layer-rescue.md`](2026-11-21-three-layer-rescue.md) — this repository's half of the three-layer rescue (agents_memory rows of agents_debate's plan: Wave 2, Wave 8, rows 9.3, 10.3, 10.4, 10.6, 10.7, wave K's K.M1 to K.M3 and the final review's fixes) | in progress: every row done on `rescue/2026-11-21-memory-hardening` (`4a980994`), with the final review's fixes and its remainder; full gate PASS on `917fe882`, fast gate PASS on `4a980994` in a clean environment (2026-11-28); the image step has no run on the last commit, for want of the owner's Docker engine; pushed on 2026-11-28 (head `c11abba5`), open in pull request #16, awaiting the owner's review, not merged | dev worker | agents_debate's plan and tracker (its branch `review/2026-11-21-three-layer-review`); its gates read this checkout | the owner restarts Docker Desktop, then the full gate without `--fast` on `4a980994` or its successor ([issue](../issues/2026-11-28-platform-image-not-built-on-the-final-tree.md)); the browser suite run with the owner's live stack ([issue](../issues/2026-11-27-workbench-browser-suite-never-run.md)); the owner's decisions on the retention window and the breaker's scope; then the review of pull request #16 with agents_debate's #3 (both open since 2026-11-28, neither merged) |
| [`2026-11-19-release-rescue/`](2026-11-19-release-rescue/2026-11-19-release-rescue.md): fix every 2026-11-19 review finding, redesign the interfaces (UI, HTTP, MCP, CLI, Skill; bilingual EN/ZH), and overhaul to native per-workspace RAGFlow isolation | done | dev worker (Claude) | [2026-11-19 review](../review/2026-11-19-release-candidate-review/README.md) | Owner decisions answered 2026-11-19; executing on branch `rescue/2026-11-19` (cut from `0e8de3a`). Phase 0 done 2026-11-20, tagged `v0.1.1` locally ([evidence](../changelogs/2026-11-20-rescue-p0.md)); Phase 1 exit passed 2026-11-20, full `scripts/gate_local.sh` PASS on `f4535eb` ([evidence](../changelogs/2026-11-20-rescue-p1.md)); `v0.1.2` tagged locally, owner gate-record ticks pending; Phase 2 (structure splits) done 2026-11-20, full gate PASS on `d8aae43` ([evidence](../changelogs/2026-11-20-rescue-p2.md)); Phase 3 (0.1.3 domain and data) done 2026-11-20, full gate PASS on `c13faf3`, `v0.1.3` tagged locally ([evidence](../changelogs/2026-11-20-rescue-p3.md)); Phase 4 (0.2.0-rc1 interface v1) done 2026-11-20, full gate PASS on `e1d92b1`, `v0.2.0-rc1` tagged locally ([evidence](../changelogs/2026-11-20-rescue-p4.md)); Phase 5 (0.2.0-rc2 human surfaces) done 2026-11-20, full gate PASS on `4ca71fa`, `v0.2.0-rc2` tagged locally ([evidence](../changelogs/2026-11-20-rescue-p5.md)); Phase 6 (0.2.0 ops and release) done 2026-11-20, exit checks 1-9 on a compose stack, full gate PASS on `1ed13e4`, `v0.2.0` tagged locally ([evidence](../changelogs/2026-11-20-rescue-p6.md)); Phase 7 (0.2.1 structure and docs truth) done 2026-11-20, full gate PASS on `2bf7366`, `v0.2.1` tagged locally, 0.3.0 alias-removal ticket opened ([evidence](../changelogs/2026-11-20-rescue-p7.md), [closure](../changelogs/2026-11-20-release-rescue-closure.md)). Phase 8 (0.2.2 live acceptance) done 2026-11-20, two consecutive 8/8 acceptance passes at residue 0, full gate PASS on `6287e79`, `v0.2.2` tagged locally ([evidence](../changelogs/2026-11-20-rescue-p8.md)). Phases 9-13 shipped together as 0.3.0 (owner decision 23; [changelog](../changelogs/2026-11-20-release-0.3.0.md), [upgrade notes](../usage/upgrading-to-0.3.md)). Phase 12 (row-level security) exit run done 2026-11-21 on the main QA database at 0019 ([evidence](../changelogs/2026-11-20-rescue-p12.md)). **Outcome:** done 2026-11-21, phases 0-13 complete, version 0.3.0; 14 phases, 204 of 204 findings mapped, 0 deferred. 0.3.0 release exit: full `scripts/gate_local.sh` PASS on `89b3d9b`, two consecutive acceptance passes 10/10 at residue 0 (`20261121T031321Z-4010c8f06f2a`, `20261121T032054Z-bcaf6911f274`), `v0.3.0` tagged locally ([record](../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21)). **0.3.1** (post-release closure R1-R8): full gate PASS on `aa1692f`, two consecutive acceptance passes (`20261121T050353Z-1a77f93f5182`, `20261121T050905Z-9ad57df30a9f`), `v0.3.1` tagged locally ([record](../changelogs/2026-11-21-release-0.3.1.md)). The owner ticks the `### 0.3.0` and `### 0.3.1` gate blocks and pushes the tags |
| [`2026-11-17-github-refresh.md`](2026-11-17-github-refresh.md) — whole-repository content and release-candidate audit; holds the [release gate record](2026-11-17-github-refresh.md#release-gate-record) | in_progress | Codex (record kept by the rescue dev worker) | owner key rotation, visibility check and approval; full local gate PASS | CI is retired (owner decision 4); each tag is gated by the release gate record |
| [`2026-11-17-complete-workspace-demo.md`](2026-11-17-complete-workspace-demo.md) — checked EN/ZH tutorial recordings of the workspace and RAGFlow flow | done | Codex | workspace gateway | Recordings complete; media disposition is a release gate item (PROJ-08) |
| [`2026-11-17-preserve-ragflow-capabilities.md`](2026-11-17-preserve-ragflow-capabilities.md) — preserve native RAGFlow operations behind workspace authorization | superseded | Codex | — | Superseded by owner decision 1 (deny-by-default gateway, rescue Phase 0) |
| [`2026-11-13-team-dataset-workbench-annotations.md`](2026-11-13-team-dataset-workbench-annotations.md) — dataset entry, integrated tool-layer parity, and shared annotations | done | Codex | user-approved product direction | Workspace gateway, native RAGFlow entry, and new annotation parity implemented; walkthrough reviewed |
| [`2026-11-16-ragflow-workspace-page-audit-guide.md`](2026-11-16-ragflow-workspace-page-audit-guide.md) — audit native RAGFlow pages and add a small Workspace guide without redesign | done | Codex | workspace security boundary | Route audit and guide deployed; walkthrough demonstrates workspace Search and chat |
| [`2026-11-16-workspace-authz-rate-limit.md`](2026-11-16-workspace-authz-rate-limit.md) — coalesce repeated gateway membership checks that hit platform rate limits | done | Codex | RAGFlow workspace gateway | Three-second bounded cache deployed; workspace flow is included in the bilingual walkthrough |
| [`2026-10-13-deep-test-execution.md`](2026-10-13-deep-test-execution.md) — historical deep-test execution log; release acceptance remains open | owner action required | Codex | dated local QA archive excluded from release candidate | Reopen only when the owner schedules a new full acceptance pass |
| [`2026-10-13-deep-test-readiness.md`](2026-10-13-deep-test-readiness.md) — historical local/remote deployment and acceptance planning | done (planning only) | Codex | archived source requirements are excluded from the release candidate | Planning record retained; no current release acceptance is claimed |
| [`2026-09-04-review-and-fix/`](2026-09-04-review-and-fix/2026-09-04-review-and-fix.md) — historical remediation plan; review residuals before reopening | historical / residual review needed | kimi-code (lead + dev worker) | dated review record | Reconcile unresolved items against current code before assigning new work |
| [`2026-09-27-ragflow-shared-memory-audit.md`](2026-09-27-ragflow-shared-memory-audit.md) — audit RAGFlow-as-middle-platform fit, sync docs to code | done | kimi-code | — | Done 2026-09-27; follow-ups filed under [`../issues/`](../issues/README.md) (5 new) |
| [`2026-09-27-personal-memory-scenario-audit.md`](2026-09-27-personal-memory-scenario-audit.md) — English-only docs sweep + personal-memory scenario evaluation | done | kimi-code | 2026-09-27 shared-memory audit | Done 2026-09-27; gaps filed in [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md) |
| [`2026-09-27-personal-memory-wedge-fixes.md`](2026-09-27-personal-memory-wedge-fixes.md) — fix A/B-class personal-memory gaps 1–6 (Goal) | done | kimi-code (dev worker agent) | scenario audit | Done 2026-09-27; 148/184 green, ruff clean; changelog [`../changelogs/2026-09-27-personal-memory-wedge-fixes.md`](../changelogs/2026-09-27-personal-memory-wedge-fixes.md) |
| [`2026-09-27-pg-native-four-surfaces.md`](2026-09-27-pg-native-four-surfaces.md) — Postgres-native auth on API/MCP/CLI/Skills, Supabase optional | done | kimi-code (dev worker agents) | wedge fixes | Done 2026-09-27; four-surface live matrix green on PG 18.4; changelog [`../changelogs/2026-09-27-pg-native-four-surfaces.md`](../changelogs/2026-09-27-pg-native-four-surfaces.md) |
| [`2026-09-27-embedding-corpus-parity-fixes.md`](2026-09-27-embedding-corpus-parity-fixes.md) — embedding blocker + corpus file-ingest + four-surface parity | done | kimi-code (lead + 3 dev worker agents) | pg-native four surfaces | Done 2026-09-27; live upload→parse→retrieve green, 240 gates green; changelog [`../changelogs/2026-09-27-corpus-live-integration.md`](../changelogs/2026-09-27-corpus-live-integration.md) |
| [`2026-09-27-wedge-gap-closure.md`](2026-09-27-wedge-gap-closure.md) — forget→index purge, corpus tenant binding, recall budgets, integrity polish, CI smoke corpus | done | kimi-code (lead + 4 dev worker agents) | embedding-corpus-parity fixes | Done 2026-09-27; all gaps live-verified (purge round-trip, cross-tenant NOT_FOUND, budget envelope, smoke live), residue 0; changelog [`../changelogs/2026-09-27-wedge-gap-closure-live.md`](../changelogs/2026-09-27-wedge-gap-closure-live.md) |
| [`2026-09-27-team-shared-memory-design.md`](2026-09-27-team-shared-memory-design.md) — team shared memory: option decision + threat model + schema/seam design, adversarially reviewed | done | kimi-code (lead + 4 explore + 2 review agents) | wedge gap closure | Done 2026-09-27; option (b) + key-bound team scopes designed, 3 BLOCKERs/9 MAJORs reviewed in; design at [`../architecture/team-shared-memory.md`](../architecture/team-shared-memory.md); implementation = follow-up plan (M1–M4); changelog [`../changelogs/2026-09-27-team-shared-memory-design.md`](../changelogs/2026-09-27-team-shared-memory-design.md) |
| [`2026-09-28-team-shared-memory-implementation.md`](2026-09-28-team-shared-memory-implementation.md) — team shared memory implementation (M1–M4) | done | kimi-code (lead + dev worker agents) | 2026-09-27 team design | Done 2026-09-28; M1–M4 landed — live gates M1 16/16 · M2 21/21 · M3 14/14 · M4 four-surface matrix 17/17, suite 484/658, ruff clean, residue 0; changelog [`../changelogs/2026-09-28-team-shared-memory.md`](../changelogs/2026-09-28-team-shared-memory.md) |
| [`2026-09-28-team-shared-memory-followups.md`](2026-09-28-team-shared-memory-followups.md) — team shared memory follow-ups (M1–M8) + M9 closure | done | kimi-code (lead + dev worker agents) | 2026-09-28 implementation | Done 2026-09-29; every §10 deferred item executed (audit 0006, self-serve team API + invites 0007, `/agent` team semantics, A2A boundary, keyring multi-key MCP, retention 0008, `user_tenant` WON'T-DO-UNLESS, persisted CI gates) — live HTTP gate 22/22, retention gate green on the live index, suites 592 + 202, ruff clean, zero commits; changelog [`../changelogs/2026-09-29-team-followups.md`](../changelogs/2026-09-29-team-followups.md) |
| [`2026-09-29-real-user-scenario-acceptance.md`](2026-09-29-real-user-scenario-acceptance.md) — real-user, real-scenario acceptance gate (T1–T7) | done | kimi-code (lead + dev worker agents) | team followups | Done 2026-09-29; four personas, documented-flow identities only, real artifacts, all four surfaces — **86/86 live ×2, residue 0**; changelog [`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md) |
| [`2026-09-29-close-2026-09-29-gaps.md`](2026-09-29-close-2026-09-29-gaps.md) — close the two 2026-09-29 gaps (skill team verb + corpus retention) | done | kimi-code (lead + dev worker agents) | real-user acceptance gate | Done 2026-09-29; skill `list-my-teams` (selftest 23/23, gate re-run 86/86) + corpus retention (`gate_team_corpus_retention` 25/25 ×2, residue 0); changelog [`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md) |
| [`2026-09-29-close-all-open-issues.md`](2026-09-29-close-all-open-issues.md) — issue-register sweep (W1 lanes A–D + W1.5 + W2 + W3) | done | kimi-code (lead + dev worker agents) | 2026-09-29 gaps | Done 2026-09-29; 5 issues resolved (demo scripts, search metadata, CLI crumb, ruff 0.16.9, review-lows audit with 17 new issues filed), secrets issue refreshed (73 findings, rotation owner-gated, tracked-scan regression fixed scanner-side); suites 610 + 211, ruff clean both gates, zero commits; changelog [`../changelogs/2026-09-29-issue-register-sweep.md`](../changelogs/2026-09-29-issue-register-sweep.md) |
| [`2026-10-03-review-lows-closure.md`](2026-10-03-review-lows-closure.md) — disposition all 17 open 2026-09-29 review-low issues (W1 triage + W2 eight lanes + W4 closeout) | done | kimi-code (lead + dev worker agents) | 2026-09-29 issue sweep | Done 2026-10-03; all 17 RESOLVED (none needed WON'T-DO; OTel export / XFF trust / Pigsty table drop recorded owner-gated); suites 547 + 222 + 283 green, coverage floor 27% enforced in CI, ruff clean, zero commits; changelog [`../changelogs/2026-10-03-review-lows-closure.md`](../changelogs/2026-10-03-review-lows-closure.md) |
| [`2026-10-03-test-flake-elimination.md`](2026-10-03-test-flake-elimination.md) — reproduce & root-cause the two mid-wave test flakes | done | kimi-code (lead) | review-lows closure | Done 2026-10-03; not reproducible post-settle (11 consecutive green full runs); root cause = parallel-wave file mutation + >10× timing inflation under contention (same suite 219s→15s uncontended); no code defect; process rule recorded: re-run mid-wave failures after lanes settle |
| [`2026-10-03-review-wave1-fixes.md`](2026-10-03-review-wave1-fixes.md) — multirole-review remediation Wave 1 (six tiny diffs, lanes A–E) | done | kimi-code (lead + 5 dev worker agents) | 2026-10-03 multirole review | Done 2026-10-03; FULLSTACK-01/SEC-01/AI-01 + PM-02/PM-03/CRITIC-01/CRITIC-05 fixed (TDD red→green on C/D), 821 passed + ruff clean, 3 issues resolved; changelog [`../changelogs/2026-10-03-review-wave1-fixes.md`](../changelogs/2026-10-03-review-wave1-fixes.md) |
| [`2026-10-03-review-wave2-fixes.md`](2026-10-03-review-wave2-fixes.md) — multirole-review remediation Wave 2 (seven structural fixes, lanes F–L) | done | kimi-code (lead + 7 dev worker agents) | Wave 1 | Done 2026-10-03; ARCH-01/TESTING-01/PM-04/ARCH-02 + USER-01/REL-04/REL-05 fixed (TDD on F/K/L), 837 passed + ruff clean, wheel carries 8 migrations, 4 issues resolved; changelog [`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md) |
| [`2026-10-03-review-wave3-fixes.md`](2026-10-03-review-wave3-fixes.md) — multirole-review remediation Wave 3 (hygiene sweep, lanes M–S) | done | kimi-code (lead + 7 dev worker agents) | Wave 2 | Done 2026-10-03; TESTING-02/-03/-05, REL-02, CRITIC-02/-03/-04/-06/-08, CQ-01/-02, USER-02/-07 fixed; CQ-03 recorded (target structures); 860 passed + ruff clean; coverage 27.76→48.35% (floor 46); changelog [`../changelogs/2026-10-03-review-wave3-fixes.md`](../changelogs/2026-10-03-review-wave3-fixes.md) |

## Existing documents

The five `REAL_*` / `QUICK_START` / `RAGFLOW_AGENT_TEST_GUIDE` files in this directory predate this
convention (dated 2024-12-20, not `YYYY-MM-DD-name`). They are historical test/runbook guides kept
for context — see [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md)
for a summary. Leave them as-is; new plans follow the naming rule above.

## Also in this folder

- [2026-06-17-fix-and-improve-roadmap.md](2026-06-17-fix-and-improve-roadmap.md)
- [2026-06-17-production-readiness-code-review.md](2026-06-17-production-readiness-code-review.md)
- [2026-06-21-auth-login-seam.md](2026-06-21-auth-login-seam.md)
- [2026-06-21-backend-api-plan.md](2026-06-21-backend-api-plan.md)
- [2026-06-21-codex-gstack-team-routing.md](2026-06-21-codex-gstack-team-routing.md)
- [2026-06-21-local-supabase-env.md](2026-06-21-local-supabase-env.md)
- [2026-06-21-review-roadmap-with-subagents.md](2026-06-21-review-roadmap-with-subagents.md)
- [2026-06-21-single-secret-file.md](2026-06-21-single-secret-file.md)
- [2026-06-21-update-roadmap-for-dev-team.md](2026-06-21-update-roadmap-for-dev-team.md)
- [2026-06-22-memory-first-flip-design.md](2026-06-22-memory-first-flip-design.md)
- [2026-06-22-memory-wedge-build-log.md](2026-06-22-memory-wedge-build-log.md)
- [2026-06-22-ragflow-ragflow-schema-config.md](2026-06-22-ragflow-ragflow-schema-config.md)
- [2026-06-23-agents-memory-optimization.md](2026-06-23-agents-memory-optimization.md)
- [2026-06-23-phase-0-ragflow-index.md](2026-06-23-phase-0-ragflow-index.md)
- [2026-06-23-phase-1-general-memory-verbs.md](2026-06-23-phase-1-general-memory-verbs.md)
- [2026-06-23-phase-2-ragflow-write-through.md](2026-06-23-phase-2-ragflow-write-through.md)
- [2026-06-23-phase-4-one-tap-login.md](2026-06-23-phase-4-one-tap-login.md)
- [2026-06-23-ragflow-infra-on-pigsty.md](2026-06-23-ragflow-infra-on-pigsty.md)
- [2026-06-23-ragflow-ingest-retrieve.md](2026-06-23-ragflow-ingest-retrieve.md)
- [2026-06-23-ragflow-table-init.md](2026-06-23-ragflow-table-init.md)
- [2026-06-23-secret-scanner-green-gate.md](2026-06-23-secret-scanner-green-gate.md)
- [2026-08-26-bring-up-backend-for-web.md](2026-08-26-bring-up-backend-for-web.md)
- [2026-09-01-app-readme-and-stack.md](2026-09-01-app-readme-and-stack.md)
- [2026-09-27-ragflow-shared-memory-audit.md](2026-09-27-ragflow-shared-memory-audit.md)
- [2026-09-27-personal-memory-scenario-audit.md](2026-09-27-personal-memory-scenario-audit.md)
- [2026-09-27-personal-memory-wedge-fixes.md](2026-09-27-personal-memory-wedge-fixes.md)
- [2026-09-27-pg-native-four-surfaces.md](2026-09-27-pg-native-four-surfaces.md)
- [2026-09-27-embedding-corpus-parity-fixes.md](2026-09-27-embedding-corpus-parity-fixes.md)
- [2026-09-27-wedge-gap-closure.md](2026-09-27-wedge-gap-closure.md)
- [2026-09-27-team-shared-memory-design.md](2026-09-27-team-shared-memory-design.md)
- [2026-09-28-team-shared-memory-implementation.md](2026-09-28-team-shared-memory-implementation.md)
- [2026-09-28-team-shared-memory-followups.md](2026-09-28-team-shared-memory-followups.md)
- [QUICK_START.md](QUICK_START.md)
- [RAGFLOW_AGENT_TEST_GUIDE.md](RAGFLOW_AGENT_TEST_GUIDE.md)
- [REAL_ENVIRONMENT_TESTING_PLAN.md](REAL_ENVIRONMENT_TESTING_PLAN.md)
- [REAL_TESTING_GUIDE.md](REAL_TESTING_GUIDE.md)
- [REAL_TESTING_SUMMARY.md](REAL_TESTING_SUMMARY.md)
