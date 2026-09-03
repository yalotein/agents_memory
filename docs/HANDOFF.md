# Handoff

Pickup brief for a reader with **no conversation context**. Status history lives in
[`plans/`](plans/README.md) (task board + detailed plans); this file answers: what are we
trying to finish, where are we now, what is next, and what does done look like.

## What the team is trying to finish

Harden and perfect the `agents_memory` repository ("CodeSpace") so that its documented
front door is truthful, its gates are green, and its headline capability — an orchestrator
that owns memory — is real, not design-only. The trigger is a 15-dimension multi-role review
(mean score 5.6/10): the memory/auth wedge is excellent and verified, but the orchestrator
center is missing and the README quickstart cannot be followed from a fresh clone.

- Governing review: [`docs/review/2026-09-04-codespace-review/README.md`](review/2026-09-04-codespace-review/README.md)
- Governing plan: [`docs/plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md`](plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md) (tracker: same folder, `*.track.yaml`)

## Current situation

- Work happens on branch **`review-and-fix`** (created 2026-09-04 off `main`, which is the
  canonical branch — older docs saying "main is empty, work targets `new-update`" are wrong).
- This branch first establishes clean repo organization: thin `CLAUDE.md`/`AGENTS.md` routers,
  `docs/usage|issues|changelogs/` surfaces, `docs/index.md`, and the tracked plan above.
- Nothing has been fixed in product code yet; the review findings are all still open.

## Immediate next actions

1. **M1 truthful front door** — make the README quickstart executable end-to-end or downgrade
   the promise; fix `start_all.sh`/`stop_all.sh` truthfulness. Done when a fresh clone can
   follow the README to a running path, or the README says exactly what cannot run.
2. **M2 gates green** — pin `mcp<2`, declare `requests`, make `ruff check .` pass on the
   committed tree, bring the credential-endpoint tests into CI. Done when a clean
   `pip install -e .[dev]` yields green lint + green pytest incl. those tests.
3. **M3 error-path integrity** — fix `error_handlers.py` imports of absent orchestrator
   modules; add a catch-all test. Done when an unhandled exception returns the closed
   error envelope instead of an empty-body 500.

Later milestones (M4 identity unification, M5 secrets-in-history, M6 minimal orchestrator
slice, M7 deploy validation with the Pigsty stack) are specified in the plan with acceptance
evidence.

## Constraints and pickup rules

- Read [`AGENTS.md`](../AGENTS.md) / [`CLAUDE.md`](../CLAUDE.md) first; check
  [`docs/architecture/component-status.md`](architecture/component-status.md) before trusting
  any doc's claims about what is real.
- Keep `ragflow/` changes minimal and documented; secrets live only in the git-ignored root
  `secrets.env` (never commit or quote it).
- Every behavior change updates the matching docs surface in the same commit and records a
  [`changelogs/`](changelogs/README.md) entry when user-visible.
