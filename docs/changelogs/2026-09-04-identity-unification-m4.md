# 2026-09-04 — Identity unification (M4)

Work branch: `review-and-fix`. Governing plan:
[`docs/plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).
Decides review finding "two unreconciled identity planes" (framework-design F2, flagged High
by five independent reviewers).

## Decision

**Option A — platform principal canonical.** The GoTrue JWT `sub` is the single canonical
identity; `sk_am_` API keys resolve *into* it instead of forming a parallel trust boundary.
Rationale (full record:
[`identity-unification-decision.md`](../plans/2026-09-04-review-and-fix/identity-unification-decision.md)):
the data already converges on this — `keymint.mint_key` is invoked by `/provision-key` with
`tenant=user=sub`, and `api_keys` carries a `sub` column (migration 0003) — so a bridge table
would duplicate what the schema already expresses.

- Canonical scoping term: **`thread_id`** (the physical `Scope` column). `investigation_id`
  (MCP tool surface) and `session_id` (app request body) are documented edge aliases.
- Fail-closed: verification stays plane-local; the new resolver only *resolves* credentials
  already verified by their own plane.
- No schema migration; legacy `tenant != user` keys keep their namespace until re-mint.

## What changed

- New `extensions/auth/principal.py` — `Principal` dataclass, `principal_from_claims`,
  `principal_from_identity`, `resolve_thread_id` (alias resolution), canonical-term
  constants; re-exported from `extensions/auth/__init__.py`.
- `app.py` `/agent` resolves a `Principal` from verified claims and passes it into
  `_run_agent` (contract documented; `principal_id` added to the response, existing keys
  unchanged) — this is the seam M6's orchestrator slice consumes.
- Memory MCP server (`server.py`) resolves API-key identities to principals and routes
  `investigation_id` through `resolve_thread_id` into `Scope.thread_id`; error envelopes
  byte-identical.

## Evidence

- New `tests/test_principal.py`: 21 tests (JWT principal, API-key principal → same
  canonical namespace, legacy keys, composed verify→resolve path, alias conflicts,
  fail-closed paths, `Scope` round-trip).
- Suite: 143 → **164 passed, 20 skipped, 0 failed** (`pytest -m "not e2e"`); `ruff check .`
  0 errors (venv `/tmp/m2-venv`).
