# Technical Lead / Dev Worker Operations

How work is split in this repository. Both router files ([`../../CLAUDE.md`](../../CLAUDE.md),
[`../../AGENTS.md`](../../AGENTS.md)) link this guide and carry the same role summary — keep
the three in sync.

## Roles

- **Technical lead** (human or coordinating agent): defines milestone *outcomes*,
  deliverables, sequencing, constraints, checkpoints, and acceptance *evidence*. Reviews the
  developer plan once for goal alignment, obvious omissions, scope, and material risk. Does
  **not** do ground-level planning or hands-on execution. Intervenes during execution only
  for a concrete blocker, material scope/goal conflict, elevated risk, or a failed acceptance
  gate.
- **Dev worker** (any capable coding client — Claude, Codex, Kimi Code, a human): turns the
  milestone brief into the concrete engineering plan *before* implementing (affected files,
  dependencies, technical approach, tests, parallelism, verification commands, risks, record
  updates), keeps that plan current, owns implementation, TDD, routine verification, and
  first-pass review.

## Working agreement

1. **Plan first.** Multi-step work gets a dated record under [`../plans/`](../plans/README.md)
   before editing: flat `YYYY-MM-DD-<slug>.md` for simple work; once a
   `*.track.yaml` tracker exists, the plan owns a folder
   `docs/plans/<slug>/<slug>.md` + `<slug>.track.yaml` + `<slug>.track.history.jsonl`.
   [`../plans/README.md`](../plans/README.md) is the authoritative task board.
2. **Smallest end-to-end path first.** Run the smallest acceptance flow early; fix observed
   bugs, review once, then polish only for evidence or risk. Do not multiply TDD loops for
   logic that is neither uncertain nor regression-prone.
3. **Evidence-based acceptance.** A milestone is accepted only on the evidence the lead
   defined (commands run, outputs observed), not on claims.
4. **Records at milestones.** Accepted milestones update the applicable
   [`../changelogs/`](../changelogs/README.md), [`../learning/`](../learning/README.md),
   [`../issues/`](../issues/README.md), and plan records — with real evidence, never
   fabricated entries.
5. **Docs in the same change.** Architecture changes update [`../architecture/`](../architecture/README.md);
   command/install/workflow changes update [`../usage/`](../usage/README.md).

## Handoff

[`../HANDOFF.md`](../HANDOFF.md) is the cold-reader pickup brief; keep it short, current, and
plain-language.
