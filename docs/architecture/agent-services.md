# Production-Hardening Agent Services

> **Status:** ✅ present & runnable. Location: `extensions/custom_services/langchain_agent/`. Three
> of the four modules (tracing, error handlers, rate limiting) are wired into the orchestrator's
> **real** FastAPI app (`app.py`); `unified_cache` is present but not wired, and its L3 vector tier
> is a stub. They decorate the orchestrator front door — see
> [`orchestrator.md`](orchestrator.md).

Four standalone modules add production resilience around the LangChain agent HTTP service. Each is
config-driven via dataclasses with defaults, degrades gracefully when optional backends are missing,
and exposes an `add_*(app)` helper plus drop-in decorators. As of P1 the directory **is a package**
(`__init__.py` added, discovered by the root `pyproject.toml`), so the import path is
`extensions.custom_services.langchain_agent.*`. The package `__init__` deliberately does **not** import
submodules, so `import extensions.custom_services.langchain_agent.unified_cache` stays stdlib-only;
`error_handlers`, `tracing`, and `rate_limit` import `fastapi` (and `error_handlers` also `pydantic`)
at module load. Their *cross*-imports of the absent sibling modules
(`langchain_agent.supabase_memory`, `langchain_agent.ragflow_mcp`) are now **lazy and guarded**
inside the request-time exception dispatcher — a missing sibling logs a warning and the exception
falls through to the generic error envelope instead of raising (see the per-module notes below).

## `unified_cache.py` (~667 loc) — multi-tier read-through cache

- **Pattern:** abstract `CacheBackend` (ABC) → facade `UnifiedCache` → module singleton
  (`get_global_cache`/`set_global_cache`).
- **Backends:** `MemoryCacheBackend` (L1, dict + `asyncio.Lock`, stats), `RedisCacheBackend`
  (L2, lazy `redis.asyncio`, JSON, `cache:` prefix), `VectorCacheBackend` (L3 — **stub**: get/set
  are no-ops, so the advertised Qdrant semantic cache does nothing).
- **`UnifiedCache.get`:** tiered read-through L1 → L2 (backfill L1) → miss. On miss with a
  `fetch_func`: per-key lock (cache-stampede protection), optional null-caching (penetration
  protection), write-back through L1+L2. `@cached` decorator wraps async funcs against the global
  cache.
- **Degradation:** Redis import/connect failure → L2 disabled, L1-only.
- **Defaults:** Redis `redis://localhost:6379/0`, L1 size 1000/ttl 300s, L2 ttl 3600s, L3 ttl 86400s.
- **Gaps:** L3 inert (`l3_hits` always 0). L1 eviction **is** true LRU: `OrderedDict`
  with `move_to_end` on hit and `popitem(last=False)` at capacity (`unified_cache.py:110-205`).

## `rate_limit.py` (~832 loc) — throttling + circuit breaking

- **Patterns:** `TokenBucket`, `SlidingWindowLimiter`, composite `RateLimiter` (both must pass), and
  a `CircuitBreaker` state machine (CLOSED/OPEN/HALF_OPEN).
- **Breaker:** opens at `failure_threshold` (default 5), OPEN→HALF_OPEN after `timeout` (60s), closes
  after `success_threshold` successes; raises `CircuitBreakerOpenError` while open.
- **FastAPI:** `RateLimitMiddleware` enforces per-IP sliding window, then a global combined limit,
  then routes `call_next` through the breaker. The client IP is the transport peer
  (`request.client.host`) unless that peer is in `MiddlewareConfig.trusted_proxies` (IPs/CIDRs,
  comma-separated, env `AGENT_TRUSTED_PROXIES`; default empty = honor no proxy headers), in which
  case `X-Forwarded-For`/`X-Real-IP` are trusted. The per-IP table is a bounded LRU
  (`_MAX_IP_LIMITERS`; oldest entry evicted when full — a full table never 429s new IPs).
  `429` (with `X-RateLimit-*`/`Retry-After`) on throttle, `503` on open breaker.
  `add_rate_limiting(app, config)` + `GET /_internal/rate_limit_stats`. Decorators `@rate_limit`,
  `@circuit_breaker`.
- **Defaults:** 10 rps / 100 rpm / burst 20 / per-IP 50 rpm / trusted proxies: none.
- **Scope:** all state is **in-process only**, and the docstring now says so explicitly
  (`rate_limit.py:11-18`): limiter/breaker/middleware state is never shared across processes or
  instances, and there is no distributed/Redis backend — under multiple uvicorn workers each
  process counts independently.

## `tracing.py` (~614 loc) — distributed tracing

- **Pattern:** OTel-style tracer using `contextvars` for async-safe propagation. `Span` (with
  `duration` ms), `TraceContext`, `Tracer` (`start_trace`/`start_span` auto-parents/`end_span`/
  `finish_trace`); `get_tracer` singleton.
- **FastAPI:** `TracingMiddleware` extracts/propagates trace id from `X-Trace-ID` or W3C
  `traceparent`, opens a SERVER span `"{method} {path}"`, injects `X-Trace-ID` + `traceparent`
  response headers, always finishes in `finally`. `add_tracing(app)` + `GET /_internal/trace_info`.
  Decorator `@traced`, context managers `span`/`async_span`.
- **Gap:** **no OTel exporter** — spans are held in memory and dropped on finish; contexts can leak
  if `finish_trace` is never called.

## `error_handlers.py` (~436 loc) — unified error envelope

- **Pattern:** centralized exception translator. `ErrorCode` enum bucketed by domain (generic, auth,
  Supabase, RAGFlow/MCP, agent/cache), `STATUS_CODE_MAP` (RAGFlow transport/timeout → 504, Supabase
  request → 502, RLS → 403), `ErrorDetail`/`ErrorResponse` pydantic models, `create_error_response`
  → `{"error": {...}}` JSON.
- **`ExceptionHandler`** isinstance-dispatches: `SupabaseAuthError/RlsError/RequestError` (from
  `langchain_agent.supabase_memory`), `RagflowMcpError/TransportError/ToolError` (from
  `langchain_agent.ragflow_mcp`), FastAPI `HTTPException`, pydantic `ValidationError`, else
  `INTERNAL_ERROR`. `add_error_handlers(app, debug)` registers a global handler + an `X-Request-ID`
  middleware.
- **Note:** the isinstance dispatch lazily imports `langchain_agent.supabase_memory` /
  `langchain_agent.ragflow_mcp` — **absent in this checkout** — inside per-call `try/except
  ImportError` blocks (`error_handlers.py:204-215,243-254`): a missing sibling logs a warning and
  the exception falls through to the generic `INTERNAL_ERROR` envelope instead of crashing the
  handler (regression-tested in `tests/test_error_envelope.py`). This module remains the explicit
  seam to the Supabase memory layer and the RAGFlow MCP layer once those siblings land.

## Wiring & how they connect

These are **Layer-2 wrappers**, not Layer-1 or Layer-3. On startup the orchestrator's FastAPI app is
meant to call `add_rate_limiting(app)`, `add_tracing(app)`, `add_error_handlers(app)`, and use
`get_global_cache()`/`@cached` to cache expensive RAGFlow retrievals — today the orchestrator's
`create_app()` wires the three middleware but not `unified_cache`. The only in-repo consumer today
is `extensions/testing/test_vector_benchmark.py`: its `unified_cache` imports go through the new
`extensions.custom_services.langchain_agent.*` package path and resolve; only its `vector_cache_v2`
usage goes through `pytest.importorskip` and skips gracefully because the orchestrator core is not
vendored here. See [`testing-and-development.md`](testing-and-development.md).

Each module also has a runnable `main()` self-test, e.g.:
```bash
python extensions/custom_services/langchain_agent/unified_cache.py   # async self-test (stdlib-only)
python extensions/custom_services/langchain_agent/rate_limit.py      # limiter/breaker demo (needs fastapi)
python extensions/custom_services/langchain_agent/tracing.py         # tracer/span demo (needs fastapi)
```

## `/agent` team-principal contract (M3, 2026-09-29)

**Decision: a team key MAY drive `POST /agent`.** It is the one HTTP route that
admits shared-scope identities; the management routes keep rejecting them.

- **Two dependencies, one resolver (DRY).** `_resolve_principal` in
  `app.py` holds the entire Bearer-dispatch body (sk_am_ → Postgres api-key
  plane; any other bearer → optional GoTrue JWT plane). Two thin wrappers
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
