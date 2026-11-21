# Production-Hardening Agent Services

> **Status:** ✅ present & runnable. Location: `extensions/custom_services/langchain_agent/`. All
> three modules (tracing, error handlers, rate limiting) are wired into the orchestrator's **real**
> FastAPI app (`app.py`). The unwired `unified_cache` module was deleted on 2026-11-20 (rescue P1-5).
> They decorate the orchestrator front door — see [`orchestrator.md`](orchestrator.md).

Three standalone modules add production resilience around the LangChain agent HTTP service. Each is
config-driven via dataclasses with defaults and exposes an `add_*(app)` helper. The directory is a
package (`__init__.py`, discovered by the root `pyproject.toml`), so the import path is
`extensions.custom_services.langchain_agent.*`. The package `__init__` does not import submodules;
`error_handlers`, `tracing`, and `rate_limit` import `fastapi` at module load.

## `rate_limit.py` (382 loc) + `rate_limit_buckets.py` (245) + `circuit_breaker.py` (187) — throttling + circuit breaking

`rate_limit.py` holds the middleware and re-exports the limiter classes from `rate_limit_buckets.py`
and the breaker from `circuit_breaker.py`.


- **Patterns:** `TokenBucket`, `SlidingWindowLimiter`, composite `RateLimiter` (both must pass), and
  a `CircuitBreaker` state machine (CLOSED/OPEN/HALF_OPEN).
- **Breaker:** opens at `failure_threshold` (default 5), OPEN→HALF_OPEN after `timeout` (60s), closes
  after `success_threshold` successes; raises `CircuitBreakerOpenError` while open.
- **FastAPI:** `RateLimitMiddleware` enforces per-IP sliding window, then a global combined limit,
  then routes `call_next` through the breaker. The client IP is the transport peer
  (`request.client.host`) unless that peer is in `MiddlewareConfig.trusted_proxies` (IPs/CIDRs,
  comma-separated, or hostnames; env `AGENT_TRUSTED_PROXIES`; unset or empty = loopback only, compose sets `gateway`; the gateway forwards each browser address as XFF), in which
  case `X-Forwarded-For`/`X-Real-IP` are trusted. The per-IP table is a bounded LRU
  (`_MAX_IP_LIMITERS`; oldest entry evicted when full — a full table never 429s new IPs).
  `429` (with `X-RateLimit-*`/`Retry-After`) on throttle, `503` on open breaker.
  `add_rate_limiting(app, config)` + `GET /_internal/rate_limit_stats`.
- **Defaults:** 10 rps / 100 rpm / burst 20 / per-IP 50 rpm / trusted proxies: none. Env overrides:
  `RATE_LIMIT_PER_SECOND`, `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_BURST_SIZE`, `RATE_LIMIT_IP_PER_MINUTE`.
  Every gateway request reaches the platform from the gateway's address, so all Workbench users
  share one per-IP budget; raise `RATE_LIMIT_IP_PER_MINUTE` and `RATE_LIMIT_PER_MINUTE` for a
  multi-user deployment or the browser suite.
- **Scope:** all state is **in-process only**, and the docstring now says so explicitly
  (`rate_limit.py:11-18`): limiter/breaker/middleware state is never shared across processes or
  instances, and there is no distributed/Redis backend — under multiple uvicorn workers each
  process counts independently.

## `tracing.py` (411 loc) + `tracing_models.py` (90) — distributed tracing

`tracing.py` re-exports `Span`, `SpanKind` and `TraceContext` from `tracing_models.py`.


- **Pattern:** OTel-style tracer using `contextvars` for async-safe propagation. `Span` (with
  `duration` ms), `TraceContext`, `Tracer` (`start_trace`/`start_span` auto-parents/`end_span`/
  `finish_trace`); `get_tracer` singleton.
- **FastAPI:** `TracingMiddleware` extracts/propagates trace id from `X-Trace-ID` or W3C
  `traceparent`, opens a SERVER span `"{method} {path}"`, injects `X-Trace-ID` + `traceparent`
  response headers, always finishes in `finally`. `add_tracing(app)` + `GET /_internal/trace_info`.
- **Gap:** **no OTel exporter** — spans are held in memory and dropped on finish; contexts can leak
  if `finish_trace` is never called.

## `error_handlers.py` — the one error envelope (rescue P4-2)

- **Pattern:** one exception-to-code table over the framework-free catalog
  [`extensions/memory/error_catalog.py`](../../extensions/memory/error_catalog.py). Route code
  raises `MemoryError(code=...)` or lets domain errors propagate (`teams.*Error`,
  `accounts.*`, `keymint.KeyLimitExceeded`, `apikey.AuthError`, SQLAlchemy errors); `classify`
  maps each to a catalog code and `render_error` returns
  `{"error": {code, message, message_zh, request_id, details}}` with the catalog status.
- **Headers:** `X-Request-ID` equals `request_id`; `UNAUTHORIZED` adds `WWW-Authenticate: Bearer`;
  every 503 adds `Retry-After: 30`; `RATE_LIMITED` keeps the limiter's `Retry-After`.
- **Validation:** request-validation errors are 400 `VALIDATION_ERROR` with
  `details.fields = [{field, reason, allowed?}]`; values are never echoed. Unexpected exceptions
  are `INTERNAL_ERROR` and only the exception type is logged.
- No `HTTPException` is raised in product code (`tests/test_error_catalog.py` enforces it).
  Regression-tested in `tests/test_error_envelope.py`.

## Wiring & how they connect

These are **Layer-2 wrappers**, not Layer-1 or Layer-3. The orchestrator's `create_app()` calls
`add_tracing(app)` and `add_rate_limiting(app)` in `_wire_hardening` (recorded in
`app.state.wired_hardening`), then always `add_error_handlers(app)`. See
[`testing-and-development.md`](testing-and-development.md).

## `/agent` team-principal contract (M3, 2026-09-29)

**Decision: a team key MAY drive `POST /agent`.** It is the one HTTP route that
admits shared-scope identities; the management routes keep rejecting them.

- **Two dependencies, one resolver (DRY).** `_resolve_principal` in
  `app.py` holds the entire Bearer-dispatch body (sk_am_ → Postgres api-key
  plane; `ams_` → native session; any other bearer → 401). Two thin wrappers
  differ ONLY in the final shared-scope check: `require_principal`
  (`/tenant`, `/keys`, `/provision-key`) still answers **403** for team keys —
  the confused-deputy mint and removed-member `/tenant` oracle stay closed
  (T2/T11); `require_agent_principal` (bound ONLY by `/agent`) sets
  `admit_shared=True` and admits them. The JWT plane always resolves
  `tenant == user`, so `admit_shared` never changes its outcome.
- **Orchestrator scope.** `orchestrator.run_agent_step` builds its scope via
  the one shared builder `extensions.memory.scopes.scope_for` (given an
  `Identity(tenant=principal.tenant_id, user=principal.user_id)`), so the
  shared rule (`shared = tenant != user`) can never drift between call sites.
  Under a team principal: recall spans the whole team (`_read_filter` drops
  `user_id` for shared scopes), every written row keeps `user_id` = the
  authoring member's sub, and the shared uuid5 `event_group_id` form drops
  `user_id` so all members' writes on one `(team, namespace, thread)` land in
  ONE event-log group. The old `ValueError` guard is removed — the route
  split above is the only gate.
- **Thread semantics.** `thread_id` stays caller-chosen (`session_id`) within
  the shared team namespace. There is NO default thread: an absent
  `session_id` fails closed with 400 for team keys exactly as it always has
  for personal keys (`resolve_thread_id`, M4 contract unchanged). One
  `session_id` = one shared team conversation visible to every member;
  distinct `session_id`s are distinct team-visible threads; there are NO
  per-member private threads inside a team scope.
- **Surface contract.** `/agent` responses echo `tenant_id` and `sub`, which
  now diverge under team principals (`tenant_id` = team, `sub`/`principal_id`
  = member). The `four-surface-parity.md` row for this contract lands with the
  M9 closure sweep (owned by the lead's stream).
