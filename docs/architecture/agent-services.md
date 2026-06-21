# Production-Hardening Agent Services

> **Status:** ✅ present & runnable, but 🟡 not wired up here and partly stubbed. Location:
> `extensions/custom_services/langchain_agent/`. These are meant to decorate the (📐 absent)
> orchestrator's FastAPI app — see [`orchestrator.md`](orchestrator.md).

Four standalone modules add production resilience around the LangChain agent HTTP service. Each is
config-driven via dataclasses with defaults, degrades gracefully when optional backends are missing,
and exposes an `add_*(app)` helper plus drop-in decorators. As of P1 the directory **is a package**
(`__init__.py` added, discovered by the root `pyproject.toml`), so the import path is
`extensions.custom_services.langchain_agent.*`. The package `__init__` deliberately does **not** import
submodules, so `import extensions.custom_services.langchain_agent.unified_cache` stays stdlib-only;
`error_handlers`, `tracing`, and `rate_limit` import `fastapi` (and `error_handlers` also `pydantic`)
at module load. Their *cross*-imports still fail at runtime, but for a different reason now — they
reference sibling modules (`langchain_agent.supabase_memory`, `langchain_agent.ragflow_mcp`) under the
old bare `langchain_agent` name, which is absent from this checkout (see the per-module gaps below).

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
- **Gaps:** L3 inert (`l3_hits` always 0); `invalidate_pattern` ignores the pattern and clears
  everything; eviction is smallest-expiry, not true LRU.

## `rate_limit.py` (~708 loc) — throttling + circuit breaking

- **Patterns:** `TokenBucket`, `SlidingWindowLimiter`, composite `RateLimiter` (both must pass), and
  a `CircuitBreaker` state machine (CLOSED/OPEN/HALF_OPEN).
- **Breaker:** opens at `failure_threshold` (default 5), OPEN→HALF_OPEN after `timeout` (60s), closes
  after `success_threshold` successes; raises `CircuitBreakerOpenError` while open.
- **FastAPI:** `RateLimitMiddleware` enforces per-IP sliding window (IP from
  `X-Forwarded-For`/`X-Real-IP`/client), then a global combined limit, then routes `call_next`
  through the breaker. `429` (with `X-RateLimit-*`/`Retry-After`) on throttle, `503` on open breaker.
  `add_rate_limiting(app, config)` + `GET /_internal/rate_limit_stats`. Decorators `@rate_limit`,
  `@circuit_breaker`.
- **Defaults:** 10 rps / 100 rpm / burst 20 / per-IP 50 rpm.
- **Gap:** all state is **in-process** despite a docstring claiming distributed/Redis limiting.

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
- **Gap:** imports `langchain_agent.supabase_memory` / `langchain_agent.ragflow_mcp` — **absent in
  this checkout** — so `add_error_handlers` will `ImportError` at request time until those siblings
  exist. This module is the explicit seam to the Supabase memory layer and the RAGFlow MCP layer.

## Wiring & how they connect

These are **Layer-2 wrappers**, not Layer-1 or Layer-3. On startup the orchestrator's FastAPI app is
meant to call `add_rate_limiting(app)`, `add_tracing(app)`, `add_error_handlers(app)`, and use
`get_global_cache()`/`@cached` to cache expensive RAGFlow retrievals. The only in-repo consumer today
is `extensions/testing/test_vector_benchmark.py`, which still imports the bare
`langchain_agent.unified_cache` / `langchain_agent.vector_cache_v2` names — neither matches the new
`extensions.custom_services.langchain_agent.*` package path, and `vector_cache_v2` is not present at
all, so those imports do not yet resolve. See [`testing-and-development.md`](testing-and-development.md).

Each module also has a runnable `main()` self-test, e.g.:
```bash
python extensions/custom_services/langchain_agent/unified_cache.py   # async self-test (stdlib-only)
python extensions/custom_services/langchain_agent/rate_limit.py      # limiter/breaker demo (needs fastapi)
python extensions/custom_services/langchain_agent/tracing.py         # tracer/span demo (needs fastapi)
```
