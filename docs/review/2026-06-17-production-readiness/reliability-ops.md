# Reliability & Operations Findings

Part of the [2026-06-17 production-readiness review](README.md). 11 findings (1 High, 7 Medium, 3 Low).
Theme: the hardening modules leak memory and hide failures, and the ops scripts/images aren't
reproducible or restart-safe.

## High

### `Tracer._context` grows unbounded — memory leak in long-running services
`extensions/custom-services/langchain_agent/tracing.py:198-201,261-267,308-343,503-549`
- Only `finish_trace` pops from the global `_context` dict, but `start_span` auto-creates traces, and the `@traced` decorator + `span`/`async_span` context managers (the advertised primary API) call `start_span`/`end_span` but **never** `finish_trace`. Any use outside an HTTP request leaks a `TraceContext` (holding all child spans/attributes) per invocation.
- **Impact:** steady memory growth → eventual OOM in any long-lived worker using the decorator/context managers.
- **Fix:** make the decorator/context managers finish the root trace they created, or bound `_context` with a TTL/size cap; don't register auto-created traces nothing will pop.

## Medium

- **Conversation memory is an in-process dict, lost on restart / not shared** (`demo_agent/main.py:82`) — no persistence, no TTL/eviction; Postgres+Redis are provisioned and `DATABASE_URL`/`REDIS_URL` wired but never used. For a "memory" platform the demo's memory layer is effectively illustrative. → back sessions with Redis/Postgres + TTL, or clearly document as ephemeral and bound it.
- **Per-key lock dict `_locks` grows unbounded** (`unified_cache.py:360-366,425-456,493-511`) — `_get_lock()` allocates a permanent `asyncio.Lock` per distinct key (user id, query hash), removed only in `delete()`. High-cardinality keys → unbounded growth even as entries expire. → weakref/LRU-bounded lock map, or delete the lock in a `finally`.
- **`RedisCacheBackend` swallows all exceptions** (`unified_cache.py:189-256`) — every method `except Exception: return None/False` with no logging; a Redis outage is indistinguishable from a miss, and `_connected` is never reset so a dropped connection never reconnects until restart. No signal that L2 went dark. → log + metric on errors, reset connection state on connection-class errors, add a circuit breaker around L2.
- **Tracing has no real exporter** (`tracing.py:11,261-267`) — docstring claims OpenTelemetry; there is no exporter/processor/OTLP emission, and `finish_trace`'s return is discarded by the middleware. Completed traces reach no backend. → implement a real exporter (or structured-log spans), or correct the docstring.
- **Async tests rely on `pytest-asyncio` with no committed config** (`test_a2a_integration.py:132`, `test_vector_benchmark.py:547`) — no `asyncio_mode`/dependency pin, so async tests error or are silently deselected. → pin `pytest-asyncio`, set `asyncio_mode=auto` in committed config.
- **`stop_all.sh` `cd`s to a non-existent path with no `set -e`** (`scripts/stop_all.sh:16-17`) — `cd /home/xiaozhou/Projects/ragflow` fails, then `docker compose … down` runs in the wrong CWD, potentially tearing down an unrelated project and leaving real RAGFlow containers running. → `set -euo pipefail`, script-relative path, guard the `cd`.
- **Floating base-image tags break reproducibility** (`docker-compose.test.yml`: `redis:7-alpine`, `pgvector/pgvector:pg16`) — while the Supabase stack is patch-pinned, the test stack floats. → pin to explicit patch versions/digests; share the Postgres image family across test/prod.

## Low

- **No input validation / size limits on A2A params & chat message** (`demo_agent/main.py:325`) — unbounded `Dict[str,Any]`/`str`, raw content reflected into replies, no body-size guard. Bad template for real agents. → Pydantic `max_length`/shape constraints + body-size limit.
- **ivfflat index built on an empty table with fixed `lists=100`** (`scripts/init-db.sql:112`) — ivfflat clusters from existing data; building on empty yields degenerate recall until reindex. → build after bulk-load or use `hnsw`; size `lists ≈ sqrt(N)`.
- **Web-API MCP tools lack request timeouts (and use plaintext)** (`ragflow/mcp/server/server.py:969,…,1216`) — `base_url` is fixed loopback (so no SSRF), but no `timeout=` means a hung backend stalls the worker; tokens forwarded over `http`. → add `timeout=`; require `https` if `base_url` can be non-loopback.
