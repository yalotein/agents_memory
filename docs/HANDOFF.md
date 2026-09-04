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
- Repo organization is in place (thin routers, docs surfaces, tracked plan). **M1–M3 are
  done and verified** (honest README quickstart; fixed start/stop scripts; mcp pinned `<2`;
  ruff gate green; credential-endpoint tests in CI; catch-all error handler fixed with a
  regression test). Evidence: [`docs/changelogs/2026-09-04-review-and-fix-m1-m3.md`](../changelogs/2026-09-04-review-and-fix-m1-m3.md).
- M4 (identity unification) is **done**: platform principal (JWT `sub`) is canonical,
  `sk_am_` keys resolve into it, `thread_id` is the canonical scope term — decision record in
  the plan folder, seam in `extensions/auth/principal.py`, 21 new tests, suite green
  (164 passed/20 skipped). M5 is owner-gated (destructive); M6 (minimal orchestrator slice)
  is unblocked and next; M7 (deployment validation) is last.

## Immediate next actions

1. **M6 minimal orchestrator slice** — smallest real agent behind `POST /agent` consuming
   the M4 principal seam and persisting/recalling memory. Done when an authenticated chat
   request persists and recalls a memory through the orchestrator path (e2e test green).
2. **M7 deployment validation** — bring the stack up against the Pigsty Supabase and
   exercise the M1 walkthrough + memory wedge + A2A fleet with recorded evidence.
3. **M5 (owner-gated)** — secrets rotation + history scrub + CI history-scan gate. Needs
   the owner's explicit go-ahead; do not start unilaterally.

## Constraints and pickup rules

- Read [`AGENTS.md`](../AGENTS.md) / [`CLAUDE.md`](../CLAUDE.md) first; check
  [`docs/architecture/component-status.md`](architecture/component-status.md) before trusting
  any doc's claims about what is real.
- Keep `ragflow/` changes minimal and documented; secrets live only in the git-ignored root
  `secrets.env` (never commit or quote it).
- Every behavior change updates the matching docs surface in the same commit and records a
  [`changelogs/`](changelogs/README.md) entry when user-visible.
