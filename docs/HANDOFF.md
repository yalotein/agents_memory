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
  regression test). Evidence: [`docs/changelogs/2026-09-04-review-and-fix-m1-m3.md`](changelogs/2026-09-04-review-and-fix-m1-m3.md).
- M4 (identity unification) is **done**: platform principal (JWT `sub`) is canonical,
  `sk_am_` keys resolve into it, `thread_id` is the canonical scope term.
- M6 is **done**: `POST /agent` now persists and recalls memory through the orchestrator
  path (deterministic slice; LLM stage still design-only), e2e-proven against a newly
  created throwaway database (4 passed; cleanup executed). Suite: 171 passed/20 skipped;
  ruff clean.
- Remaining: **M7 deployment validation** (next) and **M5 secrets hygiene** (owner-gated —
  needs explicit go-ahead; do not start unilaterally).

## Current situation (updated after M7)

- **M7 is done: PASS 3/3** against the live local Pigsty Supabase (Apple container). All
  goal milestones (M1–M4, M6, M7) are complete with evidence in the plan log + tracker.
- The local deployment now hosts the platform's `agents_memory` database (roles +
  migrations applied during M7); one pg_hba line backs it (re-apply if Pigsty rewrites
  pg_hba — see the M7 changelog).
- **Wrap-up pass done**: live-run script fixes (start_all warns instead of failing without
  RAGFlow; REPO_ROOT and set -e bugs), `testing-and-development.md` brought current, and
  remaining work carved into `docs/issues/` (git-history secrets brief, ruff upgrade).
- **Next pickup**: M5 is down to one owner-only action — **rotate the exposed
  OpenRouter key at the provider** and update `secrets.env`. The ruling (history retained)
  is recorded in SECRETS.md and the CI `history-secret-scan` job runs the refs scan in
  advisory mode on every push
  ([`docs/issues/2026-09-04-git-history-secrets.md`](issues/2026-09-04-git-history-secrets.md)).
  `review-and-fix` is already fast-forwarded into `main`. Do not merge it again.

## Current situation (2026-09-26)

- Work on **`main`**.
- Vendored RAGFlow is upstream v0.27.2 ([`ragflow/UPSTREAM.md`](../ragflow/UPSTREAM.md)).
  The conda env is Python 3.13. `ragflow/environment.yml` creates that interpreter;
  `uv sync --frozen` installs the lock, then `uv pip install -e . --no-deps` installs
  the tree. pip cannot solve the lock.

## Constraints and pickup rules

- Read [`AGENTS.md`](../AGENTS.md) / [`CLAUDE.md`](../CLAUDE.md) first; check
  [`docs/architecture/component-status.md`](architecture/component-status.md) before trusting
  any doc's claims about what is real.
- Keep `ragflow/` changes minimal and documented; secrets live only in the git-ignored root
  `secrets.env` (never commit or quote it).
- Every behavior change updates the matching docs surface in the same commit and records a
  [`changelogs/`](changelogs/README.md) entry when user-visible.
