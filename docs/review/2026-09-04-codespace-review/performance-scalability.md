# Performance & Scalability

**Reviewer dimension:** `performance-scalability` · **Date:** 2026-09-04 · **Scope:** repo-authored code in `extensions/`, `tests/`, `config/`, plus integration-level view of vendored `ragflow/`.

## Verdict

Judged as a single-operator analyst tool, the performance engineering here is respectable — bounded pools, fast-fail timeouts, genuine leak/stampede regression tests. Judged as a multi-user memory platform, the scalability posture is **not production-grade: 4/10**. Every authenticated request pays an unpooled remote round-trip to GoTrue through the Kong gateway; all rate-limit, circuit-breaker, and cache state is per-process with explicit admissions that distributed coordination is missing; the semantic cache tier is a no-op stub and the cache has no working consumer in this checkout; the backing Postgres is a remote single instance reached over a WAN-ish gateway with default pool sizing; and the vendored RAGFlow capability layer is a heavyweight single-node stack with no resource limits. The largest single risk is the auth path: it is both the latency critical path for every API call and a hard serial dependency on one external service. None of this is hidden — the code and docstrings are unusually honest about the limits — but "honest single-process" is not "scalable".

## Strengths

- **Real, tested reliability work, not vapor.** `tests/test_cache_correctness.py`, `tests/test_cache_reliability.py`, `tests/test_cache_config.py`, and `tests/test_tracing_leak.py` are genuine regression suites: they prove true LRU eviction (`unified_cache.py:114-160`), matched-only pattern invalidation (`unified_cache.py:620-650`), a weakref-based anti-stampede lock map that cannot leak under high-cardinality keys (`unified_cache.py:462-476`), visible-and-reset Redis failure handling (`unified_cache.py:239-256`), and a bounded tracer context LRU (`tracing.py:204-211`). Most repos this size have none of this.
- **Sane DB engine hygiene.** Both engines pin `search_path`, set short `connect_timeout` (5s), use `pool_pre_ping`, and fail fast into structured errors (`app.py:56-68`, `repo.py:247-255`, `repo.py:315-336`). `app.py` additionally sets `pool_recycle=1800` to survive silent TCP drops behind load balancers — a detail people usually learn the hard way.
- **Bounded concurrency where it matters most.** The best-effort RAGFlow index projection runs on a fixed `ThreadPoolExecutor(max_workers=2)` so concurrent embedding calls cannot explode (`repo.py:61-63`), and it is fire-and-forget off the commit path (`repo.py:272-298`).
- **Idempotent, append-only writes.** The event log's `ON CONFLICT` idempotency (`repo.py:340-360`) plus projections-in-same-transaction means retries are free — a scalability property (safe client retries) most systems lack.
- **Honest configuration surface.** Cache and rate-limit tunables are env-driven with override/unset-preserves-default tests (`tests/test_cache_config.py`), and `rate_limit.py:11-19` explicitly documents the per-process limitation instead of pretending to be distributed.

## Findings

### 1. Every authenticated request does an unpooled remote GoTrue call — High

`require_user` → `verify_token` calls `httpx.get(...)` at the module level (`auth/jwt_verify.py:75-77, 93-97`). The top-level `httpx.get` convenience creates a **new client per call**, so there is no connection pooling or keep-alive: every `/agent`, `/tenant`, `/keys`, `/provision-key` request opens a fresh TCP+TLS connection to the external Pigsty Supabase through the Kong gateway, with a 10s timeout. Two consequences at multi-user scale: (a) per-request auth latency is a Kong+GoTrue round-trip with connection setup on top, which will dominate p99 on every endpoint; (b) GoTrue availability becomes a hard serial dependency for the entire API — its outage is the app's outage (mapped to 502, correctly, but still an outage). The module docstring (`jwt_verify.py:22-24`) acknowledges the trade-off; the missing piece is a shared `httpx.Client` (or local JWT verification with the `JWT_SECRET`, plus revocation checks) plus a short-TTL positive cache of verified tokens.

Related: the routes are sync `def` (`app.py:234-374`), so FastAPI runs them in a default 40-thread threadpool — acceptable for I/O, but the pool size is unconfigured and unbounded-by-default territory under slow upstreams, and there is no backpressure between the threadpool and the remote Postgres/GoTrue.

### 2. Rate limiting and circuit breaking are per-process, spoofable, and globally coupled — High

- **Per-process state.** All token buckets, sliding windows, IP tables, and breaker state live in one process's memory (`rate_limit.py:11-19` says so explicitly). The moment this runs as `uvicorn --workers N` or multiple replicas, effective limits multiply by N and the breaker opens on one replica while others keep serving. There is no Redis backend despite the docstring-era claim noted in `docs/architecture/agent-services.md`.
- **Unbounded, spoofable IP table.** `RateLimitMiddleware.ip_limiters` is a plain dict keyed by client IP with no eviction (`rate_limit.py:473, 571-578`), and the IP comes from `X-Forwarded-For` trusted unconditionally (`rate_limit.py:554-569`). Behind any proxy an attacker rotates the header → bypasses per-IP limits *and* grows the dict without bound (memory exhaustion). This is a security-adjacent scalability finding.
- **One global breaker around everything.** The single `CircuitBreaker` wraps `call_next` for *all* routes (`rate_limit.py:541-552`). Five unhandled exceptions anywhere — including a bug in one route — 503 the whole API (including `/health`, which should stay up for the load balancer) for 60s. Breakers should be per-dependency (GoTrue, Postgres, RAGFlow/MCP), not per-process.

### 3. The cache layer is real code with no working integration and no distributed story — High

`unified_cache.py` is solid in isolation (see Strengths), but: L2 (Redis) is **disabled by default** (`unified_cache.py:397`), L3 (`VectorCacheBackend`) is an admitted no-op stub whose get/set do nothing (`unified_cache.py:354-382`, gated off at `:404`), and the only in-repo consumer — `extensions/testing/test_vector_benchmark.py` — still imports the old bare `langchain_agent.*` names and `vector_cache_v2`, so its imports do not resolve (`docs/architecture/agent-services.md`). In this checkout, **nothing hot-path actually uses the cache**. When it is wired in, the anti-stampede locks and L1 are per-process (fine single-worker, duplicated and racy across workers), the global singleton (`unified_cache.py:686-700`) is per-worker duplicated, and the semantic-cache tier that would matter most for an LLM-heavy platform is unimplemented.

### 4. Tracing: bounded context, but no exporter and heavy per-request log volume — Medium

`tracing.py` fixed its leak well (LRU-bounded `_context`, `@traced` finishing owned traces, `tests/test_tracing_leak.py`). But there is **no OTel exporter**: finished traces are emitted as `logger.info` records carrying the *entire serialized span tree* in `extra={"trace": ...}` (`tracing.py:309-327`). At the middleware default of 10 rps (`rate_limit.py:34-36`) that is a multi-KB structured log record per request on the INFO path — log aggregation becomes the de-facto span store, expensive and lossy. At multi-user scale there is also no way to sample. Additionally, `Tracer._context` is not thread-safe (plain OrderedDict, no lock) — benign under asyncio but a hazard the moment sync handlers touch it.

### 5. Backing store: remote single Postgres over Kong, default pools, unbounded recall queries — Medium

- The engine uses default QueuePool sizing (5 connections + 10 overflow) per process against an **external** Pigsty Supabase behind Kong (`repo.py:247-255`). There is one remote instance, no read replica, no partitioning story; `connect_timeout=5` + `pool_pre_ping` are good, but pool size and statement timeouts are unconfigured.
- All repo I/O is **sync SQLAlchemy inside an async service world**; fine at low concurrency, but each tool call holds a connection for the duration of in-Python work.
- Recall loads **all** findings, ruled-out rows, and provenance for a scope with `ORDER BY created_at` and no `LIMIT` (`repo.py:826-863`), then scores in Python (`recall.py`). That is O(scope size) per recall and will degrade as event volume grows; there is no pagination or materialized projection for the "salient" set. `keymint.list_keys` is capped at 500 rows (`component-status.md`), showing the pattern exists — it just isn't applied to recall.
- The index-projection executor's work queue is **unbounded** (`repo.py:63, 298`): sustained writes against a slow/dead RAGFlow enqueue indefinitely (mitigated today only because the default index is a no-op).

### 6. Vendored RAGFlow: heavyweight, single-node, unbounded resources, currently blocked anyway — Medium (integration level)

Per the review scope I did not line-review vendored code. Integration-level: RAGFlow's own compose pulls a full stack (MySQL, Redis, MinIO, ES/Infinity) with **no memory/CPU limits** on the main container, and the GPU profile reserves *all* NVIDIA devices (`ragflow/docker/docker-compose.yml`). The task-executor scale-out service is commented out; the default is one container running nginx + API + executor. Separately, per `component-status.md` drift #8, embedding/retrieval is currently *broken* (`Fail to bind embedding model`), so the capability layer's cost profile is not even being exercised yet — the resource question is latent, not active. When it activates, deepdoc parsing and embedding on the same host as the orchestrator will be the first resource contention point.

### 7. Single-host, single-process deployment assumptions throughout — Medium

`scripts/start_all.sh` launches one uvicorn process (`__main__.py:48` — no `--workers`, no gunicorn). The MCP memory server is **stdio** (`extensions/memory/__main__.py`, `server.py:754-755`), i.e. one client process per server instance — by design for Claude Code, but it means the memory wedge scales by process duplication with no shared cache or pool. The demo agent (the only real A2A implementation) creates a **new `httpx.AsyncClient` per outbound A2A call** (`extensions/testing/demo_agent/main.py:351`) and keeps sessions/messages in unbounded in-memory dicts (`main.py:297-320`) — acceptable for a test fixture, but this is the reference implementation others will copy.

### 8. Small leaks and hot-path nits — Low

- `CircuitBreaker._state_history` grows forever (`rate_limit.py:301, 388-394`), and `_transition_to` uses `print()` — stdout spam per state change at scale.
- `TokenBucket.get_available_tokens` and `SlidingWindowLimiter.get_request_count` read/mutate state without their locks (`rate_limit.py:151-153, 213-221`) — races under concurrency (stats-only, low impact).
- `UnifiedCache.stats` dict is incremented without a lock (`unified_cache.py:449-455, 515-531`) — fine single-loop, wrong under multi-threaded workers.
- `app.py` `_db_engine` caches the engine on the function object (`app.py:54-70`) — works, but it is a second engine beside `MemoryRepo.from_env`'s, so a single process can hold two pools to the same remote Postgres.

## Recommendations

Prioritized for "what breaks first at real multi-user load":

1. **Fix the auth critical path.** Use a shared, module-level `httpx.Client` (pooled, keep-alive) for GoTrue calls, and add a short-TTL (60–120s) positive cache of verified token-hashes → claims so repeated calls in a session don't re-hit GoTrue. Longer term, verify JWTs locally with `JWT_SECRET` and treat GoTrue as revocation-check-only. *(Addresses Finding 1.)*
2. **Make rate limiting truthful or centralize it.** Either document "single worker only" as a hard deployment constraint, or move token buckets / IP windows / breaker state to Redis (the L2 Redis backend already exists in `unified_cache.py` as a pattern to reuse). Bound and evict `ip_limiters` (e.g. TTL-ed entries), and only trust `X-Forwarded-For` from a configured proxy CIDR. *(Finding 2.)*
3. **Scope circuit breakers per dependency**, not per app: one breaker around the GoTrue client, one around the Postgres engine, one around RAGFlow/MCP calls. `/health` must bypass breakers and rate limits. *(Finding 2.)*
4. **Wire the cache into a real hot path and make L2 the default in any multi-worker deployment.** Decide whether the semantic (L3) cache is in scope; if yes, it is the highest-leverage cache for an LLM platform and should be built before multi-tenant rollout, not after. Fix or delete the broken `test_vector_benchmark.py` imports. *(Finding 3.)*
5. **Bound recall.** Add `LIMIT` + pagination to the recall queries (or a materialized "salient" projection maintained on write), and set a statement timeout on the engine. Apply the `keymint.list_keys`-style cap pattern everywhere rows are returned to a client. *(Finding 5.)*
6. **Add a tracing exporter and sampling.** Ship spans via OTLP (even to a local collector), drop the full-span-tree INFO log or gate it behind debug, and add `Tracer._context` locking if sync handlers will touch it. *(Finding 4.)*
7. **Cap the index-projection queue** (e.g. a bounded queue with drop-and-log when full) so a slow RAGFlow cannot grow memory unboundedly. *(Finding 5.)*
8. **Set resource limits** for the RAGFlow container(s) in compose and pin the executor as a separate service before real parsing load lands; re-verify embedding works first (`component-status.md` drift #8). *(Finding 6.)*
9. **Cleanups:** truncate `_state_history` (or ring-buffer it), replace `print()` with logging in `_transition_to`, reuse a single engine/Pool across `app.py` and `MemoryRepo`, and share one `httpx.AsyncClient` in the demo agent. *(Finding 8.)*

## Summary

- **Score: 4/10 for multi-user scalability; solid single-operator foundation.** The reliability engineering is genuine and tested (LRU cache, weakref stampede locks, bounded tracer, engine hygiene) — the distributed layer is what is missing.
- **Top risk is the auth path:** an unpooled, per-request remote GoTrue round-trip through Kong on every authenticated call — latency multiplier and a hard single point of failure.
- **All protective state is per-process:** rate limits multiply per worker, the breaker is global-per-process (5 failures anywhere → whole API 503s), and the spoofable, never-evicted per-IP table is both a bypass and a memory-leak vector.
- **The cache is real but inert here:** L2 off by default, L3 a no-op stub, and its only consumer has broken imports; nothing hot-path is cached in this checkout.
- **The data layer is one remote Postgres with default pools and unbounded recall queries**, fronted by a heavyweight, resource-unlimited, currently-broken vendored RAGFlow — fine for the analyst pilot, not for tenants.
