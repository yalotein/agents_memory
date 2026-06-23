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

- One plan per file. Don't reuse an old plan file for new work — create a new dated one.
- Cross-link related architecture docs (e.g. `[orchestrator](../architecture/orchestrator.md)`) and
  related plans (`[[2026-06-17-other-plan]]`).
- When a plan changes a 📐/🟡 component, update its status in
  [`../architecture/component-status.md`](../architecture/component-status.md) as part of the work.
- Keep secrets out of plan files.

## Existing documents

The five `REAL_*` / `QUICK_START` / `RAGFLOW_AGENT_TEST_GUIDE` files in this directory predate this
convention (dated 2024-12-20, not `YYYY-MM-DD-name`). They are historical test/runbook guides kept
for context — see [`../architecture/testing-and-development.md`](../architecture/testing-and-development.md)
for a summary. Leave them as-is; new plans follow the naming rule above.
