# The breaker opens on a dead store alone: a dead index or model service closes no route

Status: open, low; an owner decision. Recorded 2026-11-27 by the final review's records (the
fixer's observation under finding AMFIX-2 of its first round; agents_debate's register row
NEW-690).

## What is wrong

Since the fix of AMFIX-2 the per-route circuit breaker opens only on dead-store answers:
`errors.note_dead_store` sets the flag on the request's state for `STORE_UNAVAILABLE` alone
(`agents_memory/memory/errors.py:126`), and the limiter reads that flag. A document service or a
model service that is down answers `RAGFLOW_UNAVAILABLE` or `MODEL_UNAVAILABLE` to every caller
of the route, and the route stays open: each call waits out the dependency's own timeout and
holds its worker for that long.

## Risk

A dead RAGFlow or model provider turns every call of the document or agent routes into a wait,
with no breaker to fail fast. The answer is honest (each caller gets the code), but the
platform's workers are held for the length of each timeout while the dependency is down.

## Proposed fix

An owner decision first: should these two dependencies open a breaker of their own? If yes, key
the breaker by dependency as well as by route (a dead index must not close a route that needs no
index), count `RAGFLOW_UNAVAILABLE` and `MODEL_UNAVAILABLE` answers towards it, and add the cases
to `tests/test_rate_limit_breaker.py`.

## Acceptance checks

- The decision is recorded here, either way.
- If yes: five dead-index answers open the document routes' breaker and five dead-model answers
  the agent route's, while a `MAIL_NOT_CONFIGURED`, `WORKSPACE_PREPARING` or `STORE_UNAVAILABLE`
  answer on another route opens nothing of theirs.

## Why recorded, not fixed

The fixer of AMFIX-2 judged each answer by its code and left the breaker's scope as it was;
whether a dependency that is not the store should close a route is a product decision.
