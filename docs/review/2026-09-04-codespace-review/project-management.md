# Project Management & Repo Hygiene

**Reviewer:** project-management · **Date:** 2026-09-04 · **Scope:** git/branch strategy, plans/review
conventions, instruction-file maintenance, licensing/packaging metadata, ignore/LFS hygiene,
partial-snapshot risk, momentum.

## Verdict

This repository has **unusually strong process discipline for a solo/small project** — dated plan
files that double as execution logs, a standing review directory, an honest "reality check" status
matrix, CI hard-gates, and a clean working tree — but the agent-facing instruction files
(`AGENTS.md`/`CLAUDE.md`) have drifted badly from git reality, committed secrets remain recoverable
from history, and branch strategy has quietly inverted (everything now lives on `main`, the branch
the docs say is empty). The partial snapshot (no orchestrator core, no A2A server package, no Vue
frontend) is well *documented* but remains the largest project-level risk. **Score: 6/10.**

## Strengths

1. **Real plan discipline.** `docs/plans/` holds 22 dated plan files following the
   `YYYY-MM-DD-<kebab-name>.md` convention (`docs/plans/README.md:1`), with a real template
   (`docs/plans/TEMPLATE.md:1`) that mandates an execution log in the same file. Most June plans
   carry the required front-matter table and terminal statuses (e.g.
   `docs/plans/2026-06-21-codex-gstack-team-routing.md:7` — `Done`). This is rare and genuinely
   useful for handoff.
2. **Standing review convention, actually used.** `docs/review/` contains five dated review
   directories, including the 78-finding `2026-06-17-production-readiness/` with per-aspect files
   (`correctness.md`, `security.md`, …) and a `README.md` index — exactly the pattern
   `AGENTS.md:29` mandates. The project reviews itself.
3. **Honest reality documentation.** `docs/architecture/component-status.md:1` is explicit that
   this is a partial snapshot, lists doc↔code drift item by item (`component-status.md:46`), and
   marks design-only components with a 📐 legend. A PM can trust this repo's self-description more
   than most.
4. **Licensing done right.** `LICENSE` (MPL-2.0) plus a `NOTICE` that correctly handles the
   vendored, *modified* RAGFlow (Apache-2.0 attribution + modification notice per §4(b)),
   documents the external Supabase dependency, and points non-vendored code at the top-level
   license. This is the correct, often-skipped, treatment.
5. **Secret hygiene at the working-tree level.** `.gitignore:147-159` has a considered
   secret-bearing-files section with a tracked `secrets.env.example` escape hatch, backed by a CI
   secret-scan gate (`.github/workflows/ci.yml:37`) and `SECRETS.md` policy.
6. **Momentum is real and recent.** 55 commits on `main`, latest `2026-09-03` (`33d327c`); the
   last 8 commits are substantive README/app-demo work. Two contributors, clean `git status`.
   CI runs lint + secret scan + pytest unit tests + Postgres-backed memory hard-gates
   (`.github/workflows/ci.yml:16-48`).

## Findings

### High — Agent-facing instruction files contradict git reality

`AGENTS.md:41` states "**`main` is empty; real code is on feature branches (this work targets
`new-update`)**", and `CLAUDE.md` repeats "**`main` is empty.**" Verified: `main` (=`origin/main`)
contains all 55 commits; both `origin/master` and `origin/new-update` are *ancestors* of `main`
(`git merge-base --is-ancestor`), and `main` is ~9 commits **ahead** of `new-update` (the README
demo-video work, `9f34a55..33d327c`). Every agent that reads `AGENTS.md` first — which the repo
itself mandates — is being told to target a stale branch and to believe the code it sees isn't real.
The same files carry a stale machine-specific path: `CLAUDE.md` says the repo lives at
`/home/frankji/Projects/Yalotein/agents_memory`, but this checkout is `/Users/frankji/...` — ironic,
since `AGENTS.md:49` warns about machine-specific paths in docs.

### High — Committed secrets remain recoverable from git history

The 2026-06-17 review found committed secrets; containment (`8ec44ec security(P0): emergency secret
containment`) removed them from the *tree* only. A pickaxe search for JWT-header strings
(`git log -S 'eyJhbGciOi' --all`) still hits `6791505` (initial commit), `353e5e8`/`de79aad`,
`8ec44ec`, and `04f77ee`. If any of those were ever live (hosted-project keys, per the drift note
at `component-status.md:69-73`), they must be treated as compromised-forever and rotated, and the
history needs `git filter-repo` + force-push before this repo is shared or open-sourced. Current
tracked files are clean per CI, but history is the exposure.

### Medium — Branch strategy is undocumented and inverted

Three permanent-looking branches exist remotely (`master`, `main`, `new-update`) plus six
feature branches (`feat/*`, `fix/*`, `feature/*`, `copilot/*`), with no documented strategy in
`docs/architecture/repository-layout.md` or anywhere else. `master` and `new-update` are both
frozen ancestors of `main`; several `feat/phase-*` branches were merged via merge commits with
duplicated messages (e.g. `a492d69`/`10778f6` are the same Phase-1 change twice). A newcomer cannot
tell which branch is canonical without running `git log`. The doc/instruction staleness above is a
symptom of this.

### Medium — `pyproject.toml` metadata is incomplete and version is stale

`pyproject.toml:5-9` has name/version/description/requires-python but **no `license`, `readme`,
`authors`, `urls`, or `classifiers`** despite `LICENSE` (MPL-2.0) and `README.md`/`README_zh.md`
sitting right there — `pip show agents-memory` will show none of it, and a built sdist would lack
the license/README. Version has been `0.1.0` since the initial commit (`6791505`) despite four
shipped phases (memory wedge, auth seam, CLI, RAGFlow write-through) — the repo now markets itself
with an app-style README and demo video but has never cut a release, tagged a version, or kept a
CHANGELOG (neither exists).

### Medium — Plans-directory template adherence is decaying

The two most recent plans — `docs/plans/2026-08-26-bring-up-backend-for-web.md` and
`docs/plans/2026-09-01-app-readme-and-stack.md` — drop the TEMPLATE front-matter entirely (no
Owner/Status/Date table; `grep -c Status` = 0 for both) and are written in Chinese while every
governing doc is English. They are good execution logs in spirit, but they don't follow the
convention the repo calls "non-negotiable" (`AGENTS.md:24`). Separately, `docs/plans/` is polluted
with non-plan files that ignore the naming convention: `QUICK_START.md`,
`RAGFLOW_AGENT_TEST_GUIDE.md`, `REAL_ENVIRONMENT_TESTING_PLAN.md`, `REAL_TESTING_GUIDE.md`,
`REAL_TESTING_SUMMARY.md`, `README.md` — these are guides/summaries, not dated plans, and belong in
`docs/` or `docs/architecture/`.

### Medium — Partial snapshot is the project's largest delivery risk

Per `component-status.md:27,32,38`, the LangGraph orchestrator **agent body**, the A2A
`extensions/a2a/` package (only `skills.py` exists), and the memory tables' DDL are all 📐
design-only; `test_a2a_integration.py` cannot even be collected (`component-status.md:32`). The
repo's stated reason for existing — "a LangGraph orchestrator that owns memory" — is the part that
is *missing*; what is real and working is the memory MCP wedge, auth seam, and RAGFlow capability
layer. The docs are admirably honest about this, but honesty doesn't mitigate schedule risk: any
milestone that depends on the orchestrator is currently un-estimatable, and the "conflicting done
claims" drift item (`component-status.md:81-83`) shows the project has already confused itself once
about Phase 1–3 completion.

### Low — Binary churn and repo bloat in git history

`.gitattributes:1` manages LFS for exactly one file (`ragflow/rag/res/huqie.txt`), while binary
assets churn in plain git: `docs/assets/demo-video/demo.mp4` exists as two distinct blobs
(~2.1 MB and ~2.3 MB) across the last 5 commits, and a 42 MB `supabase-project/supabase-images.tar.gz`
(plus ~25 MB of large SVGs) sits in history even though removed from the tree (`.git` is 121 MB).
Screenshots are currently under `docs/assets/screenshots/` untracked-in-history-light, but the
trend (4 video-iteration commits in a week) will grow history. Use LFS for media or accept the
bloat deliberately.

### Low — Velocity is bursty and effectively single-maintainer

Commit histogram: 47 commits in 2026-06, then **zero until 2026-09** (July–August silent), then 8
commits in the first three days of September. Two committer identities (frankji 45, rebeccaz4 10 —
both likely operator + AI-agent personas). That's fine for a personal project, but if the gstack
"team workflow" (`AGENTS.md:54`) and dev-team docs (`2026-06-21-update-roadmap-for-dev-team.md`)
imply collaborators, there is no bus-factor protection: no second reviewer, no protected-branch or
PR-only enforcement visible in CI (a single `ci.yml`, no branch protection evidence), and review
reports are written by the same actors doing the work.

### Low — Recent plans encode a different machine/branch reality

`docs/plans/2026-08-26-bring-up-backend-for-web.md` documents `/home/xiaozhou/Projects/agents_memory`
on branch `master` — a third machine and a third branch name. Combined with the stale paths in
CLAUDE.md, the project has at least two (likely three) machine realities, and the docs' "adapt and
note" policy (`component-status.md:87-90`) means every agent run pays rediscovery cost.

## Recommendations (prioritized)

1. **Fix `AGENTS.md`/`CLAUDE.md` branch truth this week.** Replace "`main` is empty; target
   `new-update`" with the verified topology: `main` is canonical and integrates everything;
   `master`/`new-update` are historical ancestors. State one canonical branch and delete or
   clearly archive the others. (This is the single cheapest, highest-leverage hygiene fix.)
2. **Resolve the secrets-in-history question definitively.** Confirm whether the historical keys
   were rotated; if not, rotate now. Then either `git filter-repo` the history (and force-push)
   or add an explicit, dated note in `SECRETS.md` stating history contains revoked test-only keys
   and the repo must never be made public as-is. Silence on this is the worst option.
3. **Decide the orchestrator question and record it as a plan.** Either vendor/write the
   orchestrator core or formally rescope the project around the (real, working) memory MCP wedge +
   auth seam. Update `component-status.md` and the README headline accordingly — the current
   framing oversells relative to the code.
4. **Complete `pyproject.toml` metadata:** add `license = {file = "LICENSE"}`, `readme`,
   `authors`, `urls`; introduce `VERSION`/git tags and a one-page `CHANGELOG.md` seeded from the
   phase commits.
5. **Re-enforce plan-template adherence:** ask authors/agents to copy `TEMPLATE.md` (including the
   status table) for every new plan, keep one language (English) in governing docs, and move the
   six non-plan guide files out of `docs/plans/` into `docs/` or `docs/architecture/`.
6. **Write down the branch strategy** in `docs/architecture/repository-layout.md` (trunk-based on
   `main`? PRs required? what happens to `feat/*` after merge?) and prune merged feature branches.
7. **Put media under LFS** (or a `docs/assets` policy): track `docs/assets/**/*.mp4`, `*.png`,
   `*.gif` via Git LFS to stop history growth from demo iterations.
8. **Longer-term:** add branch protection / require PR + green CI on `main` if the "team workflow"
   is to mean anything, and schedule the July–August-style gap as a risk (unreviewed solo merges
   during bursty periods).

## Summary

- **Process discipline is a genuine strength** — dated plans with execution logs, a used review
  directory, an honest status matrix, CI hard-gates, and correct LICENSE/NOTICE handling. That
  infrastructure is real and working, not design-only.
- **The #1 PM flag is instruction-file staleness:** `AGENTS.md:41` and `CLAUDE.md` tell every
  agent that `main` is empty and to work on `new-update`, when in fact `main` is canonical and
  ahead of it — a self-inflicted misdirection tax on every future agent session.
- **Committed secrets were contained in the tree but not in history** (`git log -S 'eyJhbGciOi'`
  still hits the initial commit); rotation status is unverifiable from the repo and must be
  confirmed.
- **The project's headline capability (the memory-owning orchestrator) is design-only**, while the
  shipped reality is the memory MCP wedge + auth seam + vendored RAGFlow; packaging metadata,
  versioning, and branch strategy have not caught up with how much has actually shipped.
- **Momentum is real but bursty** (47 commits June, zero July–August, 8 in early September), with
  effectively one maintainer and no enforced review gate on `main`.
