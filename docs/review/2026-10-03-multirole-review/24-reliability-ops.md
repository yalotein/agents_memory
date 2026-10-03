# reliability-ops — score 7.4

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

# reliability-ops review — agents_memory @ a859ed4 + working tree

Scope: the HTTP run loop and middleware stack, unified_cache (L1/L2/L3), rate_limit,
tracing, the MCP stdio server lifecycle, every httpx client, the repo/engine lifecycle in
app.py + repo.py, start/stop process management, and the compose restart posture. I read
the tree directly and drove the middleware stack from the code; the five live CI gates
were taken as scout-provided facts (local-only, unwired in GitHub Actions).

## Overall verdict

This is a careful codebase on the request path. A full sweep of `extensions/` confirms
**every outbound network call carries an explicit timeout**: GoTrue at 10s/5s
(`auth/gotrue.py:23`), JWT verification at 10s/5s (`auth/jwt_verify.py:42`), the RAGFlow
httpx client at 30s (`extensions/memory/ragflow_index.py:160`), the CLI at 15s
(`cli.py:947-963`), and the dormant recall-LLM client at 20s (`recall.py:815`). Writes are
idempotent at the SQL level (`ON CONFLICT … DO NOTHING` + existing-row replay,
`repo.py:439-497`), and the RAGFlow seams degrade honestly — `degraded: true` + reason +
empty results, never fabricated data — across `search_memory`, `search_corpus`, and the
corpus ingest trio. The 2026-10-03 hardening pass was real: `_MAX_IP_LIMITERS`,
`_STATE_HISTORY_MAX`, the tracer's bounded LRU `_context`, and the WeakValueDictionary
lock cache are all present and test-pinned (`tests/test_rate_limit.py`,
`tests/test_tracing_leak.py`, `tests/test_cache_reliability.py`).

What remains is a set of second-order reliability gaps — none Critical, most one- or
two-line fixes, two of them true unbounded-growth structures left on hot paths.

## Findings (worst first)

**1. Default exposure (Medium).** The canonical entrypoint binds `0.0.0.0`
(`__main__.py:21`) and two unauthenticated endpoints ride along:
`/_internal/rate_limit_stats` (`rate_limit.py:663`) discloses per-IP counters and breaker
states — perfect reconnaissance for evading the limiter — and the tracing middleware
records `http.url` including query strings into every emitted trace
(`tracing.py:462,315`). This is documented (`docs/architecture/orchestrator.md:166`) and
was flagged by the 2026-09-04 review, but it is still open, and the compose test rig at
least pins loopback while the app itself does not.

**2. Unbounded per-path breaker dict (Medium).** The 2026-10-03 fix scoped breakers per
route path but left `self.circuit_breakers` (`rate_limit.py:499,578-591`) uncapped.
Param'd routes (`/invites/{id}/accept`, `/teams/{t}/members/{u}`) make paths
attacker-influenced, so unauthenticated requests mint one `CircuitBreaker` (lock + deque
+ config) per distinct path, for process lifetime. The fix closed the state-history leak
inside each breaker but not the table of breakers.

**3. IP-limiter table full ⇒ permanent 429 (Medium).** At 10k entries
(`_MAX_IP_LIMITERS`), `_check_ip_limit` returns False for every new IP
(`rate_limit.py:614-616`) and nothing ever evicts — one spoofed-XFF scan (XFF is trusted,
a documented carve-out) locks out all legitimate users until restart, indistinguishable
from real abuse.

**4. Unbounded RAGFlow projection queue (Medium).** `_INDEX_WORKERS` is a 2-thread pool
with a fire-and-forget, unbounded `submit` (`repo.py:67,397`); each queued closure pins
the memory text, and each upsert can hold a worker for ~30s of parse polling
(`ragflow_index.py:476-484`). A slow RAGFlow converts memory writes into a silent OOM
queue while Postgres keeps succeeding — the worst availability interaction I found.

**5. No disposal anywhere (Medium).** `dispose()` exists (`repo.py:367`) but no
production caller invokes it for the FastAPI singletons (`app.py:76-91`), the MCP server
(`server.py:1387-1388`), or `RagflowIndex`'s httpx client. Only the index-worker pool has
an `atexit` (`repo.py:77`). Under `--reload` or a supervisor loop this leaks pooled
connections and clients on every cycle.

**6–7. Latent cache issues (Medium/Low).** The Redis L2 client sets no socket timeouts
(a black-holed Redis hangs the coroutine forever) and `_record_failure` drops the client
without `aclose()` (`unified_cache.py:228,251-252`) — latent because L2 is off and the
module is not wired into any route. Same file: `lockout_timeout` (`:406`) is documented
but never enforced — the per-key lock in `get()` has no `wait_for` — and
`half_open_max_calls` (`rate_limit.py:301`) is incremented but never compared. A hung
`fetch_func` wedges its key for all later callers.

**8–9. Pool-per-request httpx (Low).** `gotrue.py:47`, `jwt_verify.py:87`,
`server.py:1298`, and `recall.py:855` all use top-level `httpx.get/post` — a fresh
connection pool per call, no keep-alive — and JWT verification is a remote round-trip on
every protected request, executed on the 40-thread anyio pool that serves every sync
route. `search_corpus` additionally captures `ragflow_key` at build time (sending
"Bearer None" if unset) with a raw 60s timeout.

**10–12. Ops hygiene (Low).** `stop_all.sh` prints "stopped" without waiting for exit or
escalating; `start_all.sh` uses a fixed `sleep 3` health gate that can false-fail a slow
boot while leaving the process running. `corpus_upload` has no payload size cap. The
append-only event ledger grows forever with no snapshot story, and retention enforcement
is CLI-manual only — nothing schedules it.

## PII in logs

Checked: memory content is never logged on any path I read (projection failures log the
function name + exception, not text; envelopes return exception *types* to the calling
key holder only). The one genuine leak surface is the tracing middleware's full-URL
attribute + per-request INFO dump, covered by finding 1.

## The two limits to set before the next run

1. **Bind and gate**: `AGENT_HOST=127.0.0.1` as the default and a shared-secret check on
   the two `/_internal/*` endpoints (or a separate admin listener). ~15 lines; closes the
   only remotely reachable exposure.
2. **Bound the projection queue**: cap pending `_INDEX_WORKERS` submissions (drop-and-count
   past ~500, surfaced via the stats seams). This is the single remaining OOM vector that
   activates without any operator mistake — a slow RAGFlow is enough.

## What this role would do first

>-
