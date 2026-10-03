# Circuit breaker wraps the whole app; rate-limit internals leak memory and use `print`

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Fixed in `extensions/custom_services/langchain_agent/rate_limit.py`, evidenced by the new
`tests/test_rate_limit.py` (7 tests, all passing; this module previously had no tests and
also closes the rate-limit test item of `2026-09-29-test-suite-hygiene.md`):

- The breaker is now scoped per route path (`circuit_breakers: dict[str, CircuitBreaker]`,
  `RateLimitMiddleware._get_breaker`); `/health` and `/_internal/*` bypass the breaker
  entirely (`_is_breaker_exempt`). Proven by `test_breaker_is_scoped_per_route_path` and
  `test_health_and_internal_routes_bypass_breaker` (tripped `/flaky` breaker → `/flaky` 503
  while `/ok`, `/health`, `/_internal/rate_limit_stats` all stay 200).
- `_state_history` is a `deque(maxlen=_STATE_HISTORY_MAX)` (1000); proven by
  `test_state_history_is_bounded`.
- `_transition_to` logs via `logging.getLogger(__name__).info`; no `print(` remains outside
  the `__main__` demo block (proven by `test_state_transition_logs_via_module_logger` plus a
  source scan).
- The unlocked stats getters (`get_available_tokens`, `get_request_count`) were left
  synchronous by decision — documented as intentional stats approximations in their
  docstrings (async conversion ripple too large; the bounded fix prompt explicitly allows
  the docs route).
- The per-IP limiter table is capped (`_MAX_IP_LIMITERS = 10_000`; unknown IPs rejected when
  full); proven by `test_ip_limiter_table_is_bounded`. Burst/below-threshold behavior pinned
  by `test_burst_over_capacity_returns_429_with_retry_after` and
  `test_below_threshold_requests_pass`.
- Carve-out: X-Forwarded-For blind trust (former `rate_limit.py:553-558`) remains
  owner-gated — honoring XFF is a trusted-proxy deployment decision, not fixable in-module.

Verification: `.venv/bin/python -m pytest tests/test_rate_limit.py -q` → 7 passed;
`.venv/bin/python -m pytest tests -q` → 225 passed with the only 2 failures in another
lane's in-flight `tests/test_chat_session_store.py` (unrelated HOME-path logic);
`ruff check` on both touched files → all checks passed.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[ai-agent-design F9](../review/2026-09-04-codespace-review/ai-agent-design.md),
[performance #8](../review/2026-09-04-codespace-review/performance-scalability.md)
(`_state_history`, `print`, unlocked reads). (The related XFF-trust and per-IP table
growth items are rated Medium in [ai-agent-design F5](../review/2026-09-04-codespace-review/ai-agent-design.md)
and [performance #2](../review/2026-09-04-codespace-review/performance-scalability.md) — fix
them in the same pass if convenient.)

## What is wrong

Verified still present on 2026-09-29 in `extensions/custom_services/langchain_agent/rate_limit.py`:

- The single `CircuitBreaker` wraps `call_next` for **all** routes (`rate_limit.py:541-552`).
  Breakers exist for external dependency failure (GoTrue, Postgres, RAGFlow); here any
  unhandled 500 from any route increments `failure_count` and will eventually 503 the
  whole service — a localized bug becomes a global outage, including `/health`.
- `_state_history` grows forever (`rate_limit.py:301,388-394`) — a small per-process leak.
- `_transition_to` logs via `print` (`rate_limit.py:394`) instead of the module logger —
  stdout spam per state change.
- `TokenBucket.get_available_tokens` / `SlidingWindowLimiter.get_request_count`
  read/mutate state without their locks (`rate_limit.py:151-153,213-221`) — races under
  concurrency (stats-only, low impact).

## Risk

Low at single-user scale; the breaker-scope item amplifies any future handler bug into a
full outage, which is exactly the failure mode a circuit breaker should contain.

## Bounded fix prompt

Scope the breaker per dependency (or at minimum exclude `/health` and map handler
exceptions so they do not trip the dependency breaker); ring-buffer or cap
`_state_history`; switch `_transition_to` to the module logger; take the locks (or
document stats-approximation intent) in the two getters.

## Acceptance checks

- A test that raises inside one route does not open the breaker for other routes.
- `_state_history` is bounded (assert len ≤ cap after N transitions).
- No `print(` remains in `rate_limit.py` outside the `__main__` demo block.
