# Hardening services: rate limits, tracing and errors

This page describes the modules that protect the platform's HTTP service: rate
limiting with a circuit breaker, the request body limit, request tracing, and the shared error
envelope. It also records how the agent step behaves under a team key. Read it if you operate
the platform behind a proxy, tune its limits, or change how errors are reported.

**Status: present, runnable and wired.** The modules live in `agents_memory/platform/` and are
wired into the real app (`app.py`). They wrap the platform's front door, described in
[`orchestrator.md`](orchestrator.md). An older cache module, `unified_cache`, was never
wired and was deleted on 2026-11-20.

## How they are wired

`agents_memory/platform/` is a Python package, so the import path is `agents_memory.platform.*`.
The package `__init__` imports no submodules. `error_handlers`, `tracing` and `rate_limit`
import `fastapi` when they load.

Each module is configured by a dataclass with defaults and offers an `add_*(app)` helper.
`create_app()` in `app.py` first adds `BodyLimit` (`body_limit.py`), so that pure-ASGI
middleware sits innermost, just ahead of the routers. It then calls `add_tracing(app)` and
`add_rate_limiting(app)` through `_wire_hardening`, which records what it wired in
`app.state.wired_hardening`. It then always calls `add_error_handlers(app)`. If tracing or rate
limiting fails to load, the app logs a warning and starts anyway.

These modules belong to Layer 2, the orchestrator. They are not part of RAGFlow (Layer 3)
or the entry clients (Layer 1). Testing notes are in
[`testing-and-development.md`](testing-and-development.md).

## Request body limit

A JSON route reads the whole body before it validates anything. `BodyLimit` reads at most
`MAX_BODY_BYTES` (1 MiB) of every `/am/v1` request body itself; a larger body is answered
`413 PAYLOAD_TOO_LARGE` with `details.limit_bytes`, and no route runs. A body within the limit
is handed on unchanged. `/am/v1/tools/` and the `/am/v1/mcp` mount are not limited here: they
cap their own bodies at 16 MiB. Both also bound how deep a body may nest: a value nested deeper
than `MAX_JSON_DEPTH` (64) levels is `400 VALIDATION_ERROR` naming the body. The parser takes a
value nested tens of thousands deep, and one that deep cannot even be written out again, which
is where the `mcp` package's own error report gives up and a request is left with no answer.
The mount reads a JSON body before the package parses it (`mcp_http.py`) and answers the
platform's own `400` to such a body and to one the parser cannot take; the package answers only
a malformed body itself. Every other body is handed on as it came, and a malformed one keeps the
package's own `400`. The tools RPC keeps the same bound (`json_body.py`).

The limit reads the body first and refuses it with an ordinary answer, so the refusal is rate
limited and traced like any other `4xx` and is never a failure to a circuit breaker.

## Rate limiting and the circuit breaker

Files: `rate_limit.py` holds the middleware. It re-exports the limiter classes from
`rate_limit_buckets.py` and the breaker from `circuit_breaker.py`.

**What it checks, in order.** `/health` and `/ready` pass straight through: probes are
never limited and never meet a breaker. `/health` is an `async` route, so it takes no worker
thread: it answers even while a dead store holds every thread of the pool the sync routes
share. For any other request `RateLimitMiddleware` applies
a per-caller sliding window, then the optional global limit (a `TokenBucket` and a
`SlidingWindowLimiter`, which must both pass, combined as `RateLimiter`), then passes the
request on through a `CircuitBreaker`.

- **Per caller.** A request with an `Authorization` header counts against that credential
  (keyed on its hash); any other request counts against the client IP. A request whose
  credential the platform refuses with `401` also counts against its IP, and a credentialed
  request from an IP that has spent its budget is refused, so inventing bearers does not
  escape the per-IP limit. `details.limit_type` is `credential` or `ip`.
- **The global bucket is shared by every caller and is off** unless `RATE_LIMIT_PER_SECOND`
  is above 0.
- A throttled request gets `429` with `X-RateLimit-*` and `Retry-After` headers.
- A request that meets an open breaker gets `503`.
- There is no statistics route; code in the process calls `middleware.get_stats()`.

**The circuit breaker.** It has three states: CLOSED, OPEN and HALF_OPEN. It opens after
`failure_threshold` failures (default 5), moves from OPEN to HALF_OPEN after `timeout`
(60 s), and closes again after `success_threshold` successes (default 2). While it is open,
it raises `CircuitBreakerOpenError`.

A failure is an answer that says the store is dead (`STORE_UNAVAILABLE`, whichever funnel of the
platform rendered it: the error handlers, the tools RPC or the MCP mount), or an exception that
escapes the route. Any other answer counts as a success, whatever its status: a `5xx` of the
caller's own making (a body the parser cannot take answers `400`, not `500`) or of the host (an
unset mail service answers `503 MAIL_NOT_CONFIGURED` to every request) must not close a route for
everyone. A redirect (`3xx`) counts as neither: it is not the route's answer. One breaker serves
one route template, so a parameterized route such as
`/am/v1/teams/{team_id}/members` has a single breaker for every team id: a burst spread over ids
collects on it, and rotating an id does not mint a breaker per path. A dead store opens the
breaker of each route that meets it and no other. The breaker cannot shorten a first burst:
requests already waiting on the store still wait. It refuses, at once and with
`details.reason = circuit_open`, the requests that arrive once the breaker's count of failures
reaches `failure_threshold`: a dead-store answer adds one, another answer of the route (a `401`
to a request without a bearer, for instance) takes one off, and a redirect takes nothing off it.
So four dead-store answers, a `401` and two more dead-store answers open it. The MCP mount
reached by its exact path answers a `307` and then, on the same breaker, the refused slash form,
so a client that follows the redirect is refused from its next call after `failure_threshold`
such calls.

**Which IP counts as the client.** By default the client IP is the direct peer
(`request.client.host`). The middleware trusts `X-Forwarded-For` and `X-Real-IP` only when
that peer is a trusted proxy:

- Set trusted proxies with `AGENT_TRUSTED_PROXIES`, or `MiddlewareConfig.trusted_proxies`
  in code: IPs, CIDRs or hostnames, comma-separated.
- Unset or empty means loopback only (`127.0.0.1` and `::1`).
- The platform compose file sets it to `gateway`. The gateway forwards each browser's
  address in `X-Forwarded-For`.

A trusted proxy appends to `X-Forwarded-For`, so the client is the right-most entry that is
not itself a trusted proxy; entries further left came from the client and are ignored.

The per-caller table is a bounded LRU (`_MAX_IP_LIMITERS`). When it is full the oldest entry
is dropped, so a full table never refuses a new caller with 429.

**Defaults and settings.**

| Limit | Default | Environment variable |
|---|---|---|
| global bucket, requests per second | off (0); 10 once switched on | `RATE_LIMIT_PER_SECOND` |
| global bucket, requests per minute | 100 | `RATE_LIMIT_PER_MINUTE` |
| global bucket, burst size | 20 | `RATE_LIMIT_BURST_SIZE` |
| requests per minute per caller (credential or IP) | 50 | `RATE_LIMIT_IP_PER_MINUTE` |
| trusted proxies | loopback only | `AGENT_TRUSTED_PROXIES` |

The platform compose service passes all four `RATE_LIMIT_*` settings. Workbench requests
carry the user's session as a bearer, so each signed-in user has their own budget. The
browser test suite raises `RATE_LIMIT_IP_PER_MINUTE`.

The gateway in front of the platform takes a browser's address from `X-Forwarded-For` only
when its own peer is listed in `AM_GATEWAY_TRUSTED_PROXIES` (unset: no proxy is trusted).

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
- **In FastAPI.** `TracingMiddleware` keeps the trace id from `X-Trace-ID` or the W3C
  `traceparent` header only when it is a canonical W3C trace id (32 lowercase hex digits) and
  generates one otherwise, the rule `X-Request-ID` already follows: other text a client sends
  never reaches a log line or an answer header. It opens a SERVER span named
  `"{method} {path}"`, records `http.path` and never the full URL (a query string is the
  caller's text), adds `X-Trace-ID` and `traceparent` to the response, and always finishes the
  span in `finally`. `add_tracing(app)` also adds `GET /_internal/trace_info`.
- **Limit.** There is **no OpenTelemetry exporter**. A finished trace is written once to the
  `tracing` logger at INFO (the line `trace <id> finished`, with the trace as structured
  `extra`) and then dropped from memory. A context can leak if `finish_trace` is never called.

## Errors: one envelope

File: `error_handlers.py`.

- **How it works.** One table maps exceptions to codes in the catalog
  [`agents_memory/memory/error_catalog.py`](../../agents_memory/memory/error_catalog.py), which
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
  `agents_memory.memory.scopes.scope_for`, given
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
