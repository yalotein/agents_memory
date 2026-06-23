# Backend API Plan Review

Reviewed plan: `docs/plans/2026-06-21-backend-api-plan.md`

Date: 2026-06-21

Workflow: gstack `/autoplan` adapted to Codex. CEO, engineering, and DevEx review phases were run. Design review was skipped because the plan has no UI surface. Outside-agent voices were unavailable in this host run: the Codex CLI review was discarded after it violated the review boundary, and the configured subagent tool is restricted to explicit user-delegation requests.

## Verdict

**Conditional go for P0; do not start P1 DDL or route expansion until the owner decisions are closed.**

The plan is directionally strong and correctly centers the memory wedge instead of pretending the missing RAG/orchestrator body is already real. The highest-risk parts are contract migration, tenant/provisioning side effects, idempotency semantics, and non-RLS memory-table scoping.

## Files

- [`ceo.md`](ceo.md) — premise and product-shape review.
- [`engineering.md`](engineering.md) — architecture, test, data, and contract review.
- [`devex.md`](devex.md) — first-run and developer ergonomics review.

## Top Findings

1. P0 changes the public `/agent` contract from the tested `200 accepted` placeholder to `501 agent_core_unwired`; implementation must update the app, tests, CLI/chat script, and docs in the same commit.
2. "Make `GET /tenant` read-only" requires splitting tenant resolution from provisioning, because `tenant_for()` currently upserts and is also called by `/agent`.
3. `start_all.sh` still checks for `"ok": true`, but the app returns `{"status":"ok"}` from `/health`; this will mis-detect a running agent.
4. P1 idempotency needs a concrete table, uniqueness scope, TTL, and in-flight duplicate behavior before any model call path exists.
5. Memory/checkpoint table scoping needs a named owner and an enforceable repository/query-layer pattern, with RLS required if tables live in exposed schemas.
