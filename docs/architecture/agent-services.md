# Hardening services: rate limits, tracing and errors

This page describes the three modules that protect the platform's HTTP service: rate
limiting with a circuit breaker, request tracing, and the shared error envelope. It also
records how the agent step behaves under a team key. Read it if you operate the platform
behind a proxy, tune its limits, or change how errors are reported.

**Status: present, runnable and wired.** The modules live in `extensions/platform/` and are
wired into the real app (`app.py`). They wrap the platform's front door, described in
[`orchestrator.md`](orchestrator.md). An older cache module, `unified_cache`, was never
wired and was deleted on 2026-11-20.

## How they are wired

`extensions/platform/` is a Python package, so the import path is `extensions.platform.*`.
The package `__init__` imports no submodules. `error_handlers`, `tracing` and `rate_limit`
import `fastapi` when they load.

Each module is configured by a dataclass with defaults and offers an `add_*(app)` helper.
`create_app()` in `app.py` calls `add_tracing(app)` and `add_rate_limiting(app)` through
`_wire_hardening`, which records what it wired in `app.state.wired_hardening`. It then
always calls `add_error_handlers(app)`. If tracing or rate limiting fails to load, the app
logs a warning and starts anyway.

These modules belong to Layer 2, the orchestrator. They are not part of RAGFlow (Layer 3)
or the entry clients (Layer 1). Testing notes are in
[`testing-and-development.md`](testing-and-development.md).

## Rate limiting and the circuit breaker

Files: `rate_limit.py` holds the middleware. It re-exports the limiter classes from
`rate_limit_buckets.py` and the breaker from `circuit_breaker.py`.

**What it checks, in order.** `RateLimitMiddleware` first applies a per-client-IP sliding
window, then a global limit (a `TokenBucket` and a `SlidingWindowLimiter`, which must both
pass, combined as `RateLimiter`), then passes the request on through a `CircuitBreaker`.

- A throttled request gets `429` with `X-RateLimit-*` and `Retry-After` headers.
- A request that meets an open breaker gets `503`.
- `add_rate_limiting(app, config)` also adds `GET /_internal/rate_limit_stats`.

**The circuit breaker.** It has three states: CLOSED, OPEN and HALF_OPEN. It opens after
`failure_threshold` failures (default 5), moves from OPEN to HALF_OPEN after `timeout`
(60 s), and closes again after `success_threshold` successes (default 2). While it is open,
it raises `CircuitBreakerOpenError`.

**Which IP counts as the client.** By default the client IP is the direct peer
(`request.client.host`). The middleware trusts `X-Forwarded-For` and `X-Real-IP` only when
that peer is a trusted proxy:

- Set trusted proxies with `AGENT_TRUSTED_PROXIES`, or `MiddlewareConfig.trusted_proxies`
  in code: IPs, CIDRs or hostnames, comma-separated.
- Unset or empty means loopback only (`127.0.0.1` and `::1`).
- The platform compose file sets it to `gateway`. The gateway forwards each browser's
  address in `X-Forwarded-For`.

The per-IP table is a bounded LRU (`_MAX_IP_LIMITERS`). When it is full the oldest entry is
dropped, so a full table never refuses a new IP with 429.

**Defaults and settings.**

| Limit | Default | Environment variable |
|---|---|---|
| global requests per second | 10 | `RATE_LIMIT_PER_SECOND` |
| global requests per minute | 100 | `RATE_LIMIT_PER_MINUTE` |
| burst size | 20 | `RATE_LIMIT_BURST_SIZE` |
| requests per minute per IP | 50 | `RATE_LIMIT_IP_PER_MINUTE` |
| trusted proxies | loopback only | `AGENT_TRUSTED_PROXIES` |

Behind the gateway, all Workbench users can share one per-IP budget. For a multi-user
deployment or the browser test suite, raise `RATE_LIMIT_IP_PER_MINUTE` and
`RATE_LIMIT_PER_MINUTE`.

**Limits are per process.** All limiter, breaker and middleware state lives in one
process's memory, as the module docstring in `rate_limit.py` says. Nothing is shared
between processes or instances, and there is no Redis or other shared backend. With several
uvicorn workers, each process counts on its own.

## Tracing

Files: `tracing.py` re-exports `Span`, `SpanKind` and `TraceContext` from
`tracing_models.py`.

- **How it works.** An OpenTelemetry-style tracer keeps the current trace in `contextvars`,
  so it is safe across async code. A `Span` records its `duration` in milliseconds. The
  `Tracer` has `start_trace`, `start_span` (which picks the parent automatically),
  `end_span` and `finish_trace`; `get_tracer` returns the shared instance.
- **In FastAPI.** `TracingMiddleware` reads the trace id from `X-Trace-ID` or the W3C
  `traceparent` header, opens a SERVER span named `"{method} {path}"`, adds `X-Trace-ID` and
  `traceparent` to the response, and always finishes the span in `finally`.
  `add_tracing(app)` also adds `GET /_internal/trace_info`.
- **Limit.** There is **no OpenTelemetry exporter**. Spans are held in memory and dropped
  when they finish. A context can leak if `finish_trace` is never called.

## Errors: one envelope

File: `error_handlers.py`.

- **How it works.** One table maps exceptions to codes in the catalog
  [`extensions/memory/error_catalog.py`](../../extensions/memory/error_catalog.py), which
  has no framework dependency. Route code raises `MemoryError(code=...)` or lets a domain
  error propagate (`teams.*Error`, `accounts.*`, `keymint.KeyLimitExceeded`,
  `apikey.AuthError`, SQLAlchemy errors). `classify` turns each into a catalog code, and
  `render_error` returns `{"error": {code, message, message_zh, request_id, details}}` with
  the catalog's HTTP status.
- **Headers.** `X-Request-ID` equals `request_id`. `UNAUTHORIZED` adds
  `WWW-Authenticate: Bearer`. Every 503 adds `Retry-After: 30`. `RATE_LIMITED` keeps the
  limiter's `Retry-After`.
- **Validation errors** are 400 `VALIDATION_ERROR` with
  `details.fields = [{field, reason, allowed?}]`. Values are never echoed.
- **Unexpected exceptions** are `INTERNAL_ERROR`, and only the exception type is logged.
- Product code raises no `HTTPException`; `tests/test_error_catalog.py` enforces this. The
  regression tests are in `tests/test_error_envelope.py`.

## Agent step under a team key

**A team key may drive the agent step** (`POST /am/v1/agent/messages`). A team key is an
access key pinned to one team workspace. Team keys are accepted on the agent route,
`/am/v1/a2a/*` and `/am/v1/tools`; the management routes still refuse them.

- **One resolver, two checks.** `auth/live_principal.py` resolves every bearer: an `sk_am_`
  key goes to the Postgres key table, an `ams_` token is a native session, and anything else
  is 401. Two checks build on it. `require_personal_identity` guards `/am/v1/keys*`,
  `/am/v1/teams*` and `/am/v1/invites*`, and refuses team keys with 403
  `PINNED_KEY_NOT_ALLOWED`; this keeps a team key from minting keys or probing membership.
  `require_live_principal` guards the agent route and accepts team keys.
- **Scope.** `orchestrator.run_agent_step` builds its scope with the one shared builder
  `extensions.memory.scopes.scope_for`, given
  `Identity(tenant=principal.tenant_id, user=principal.user_id)`. A scope is *shared* when
  `tenant != user`, and this rule lives in one place so it cannot drift. Under a team key:
  - recall covers the whole team (`_read_filter` drops `user_id` for shared scopes);
  - every saved row keeps `user_id` set to the member who wrote it;
  - the shared `event_group_id` (a uuid5) leaves out `user_id`, so all members' writes on one
    `(team, namespace, thread)` land in one event-log group.
- **Threads.** The caller chooses `thread_id`. It is required for team keys and personal
  keys alike; a missing one is 400 `VALIDATION_ERROR`. One `thread_id` is one team
  conversation that every member sees. Different `thread_id`s are different team threads.
  There are no private per-member threads inside a team.
- **Response.** The response's `workspace_id` is the team. The memory rows carry the member's
  own user id.
