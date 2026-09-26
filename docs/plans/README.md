# Plans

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
| [`2026-09-04-review-and-fix/`](2026-09-04-review-and-fix/2026-09-04-review-and-fix.md) — harden & perfect the repo from the 2026-09-04 review | in_progress | kimi-code (lead + dev worker) | — | Author M1–M3 engineering detail, then implement (M1–M3 parallelizable; M4 blocks M6; M5 owner-gated) |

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
- [QUICK_START.md](QUICK_START.md)
- [RAGFLOW_AGENT_TEST_GUIDE.md](RAGFLOW_AGENT_TEST_GUIDE.md)
- [REAL_ENVIRONMENT_TESTING_PLAN.md](REAL_ENVIRONMENT_TESTING_PLAN.md)
- [REAL_TESTING_GUIDE.md](REAL_TESTING_GUIDE.md)
- [REAL_TESTING_SUMMARY.md](REAL_TESTING_SUMMARY.md)
