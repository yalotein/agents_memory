# Technical Lead / Dev Worker Operations

This page explains how work is split in this repository: who decides what a piece of work
must achieve, who plans and builds it, and what records it leaves. Read it before you take
on a milestone, whether you are a person or a coding agent.

A *milestone* is a piece of work with a clear outcome, such as "team invites work end to
end". Both router files ([`../../CLAUDE.md`](../../CLAUDE.md) and
[`../../AGENTS.md`](../../AGENTS.md)) link this guide and carry the same short role summary.
Keep the three in sync.

## Roles

**Technical lead.** A person or a coordinating agent. The lead decides what a milestone
must deliver: the outcome, the deliverables, the order of work, the constraints, the
checkpoints, and the *evidence* that will prove it is done (for example, "this command
passes against a fresh database").

The lead reviews the dev worker's plan once. The review checks that the plan meets the
goal, misses nothing obvious, stays in scope and has no serious risk. The lead does **not**
write the detailed plan or do the hands-on work. During the work, the lead steps in only
for a real blocker, a conflict about scope or goal, a rising risk, or a failed acceptance
check.

**Dev worker.** Any capable coding client: Claude, Codex, Kimi Code, or a person. Before
writing code, the dev worker turns the lead's brief into a concrete engineering plan. The
plan names the files to change, the dependencies, the technical approach, the tests, what
can run in parallel, the commands that verify the work, the risks, and the records to
update.

The dev worker keeps that plan current and owns the implementation, test-driven
development, routine checks and the first review of their own work.

## Working agreement

1. **Plan first.** Before editing, open a dated plan under [`../plans/`](../plans/README.md).
   For simple work, that is one file, `YYYY-MM-DD-<slug>.md`. Once the work has a tracker
   file (`*.track.yaml`), the plan gets its own folder:
   `docs/plans/<slug>/<slug>.md` + `<slug>.track.yaml` + `<slug>.track.history.jsonl`.
   [`../plans/README.md`](../plans/README.md) is the task board that lists every plan.
2. **Get the smallest end-to-end path working first.** Run the smallest acceptance flow
   early. Fix the bugs it shows, review once, then polish only where there is evidence of a
   problem or a real risk. Do not add round after round of tests for logic that is neither
   uncertain nor likely to break again.
3. **Accept on evidence.** A milestone is accepted only on the evidence the lead asked for:
   the commands that ran and the output they gave. A claim that it works is not enough.
4. **Keep records at milestones.** When a milestone is accepted, update the records that
   apply: [`../changelogs/`](../changelogs/README.md), [`../learning/`](../learning/README.md),
   [`../issues/`](../issues/README.md) and the plan. Use real evidence; never invent an entry.
5. **Update docs in the same change.** A change to the architecture updates
   [`../architecture/`](../architecture/README.md). A change to commands, installation or a
   workflow updates [`../usage/`](../usage/README.md).

## Handoff

[`../HANDOFF.md`](../HANDOFF.md) is the brief for someone picking up the work with no prior
context. Keep it short, current and in plain language.
