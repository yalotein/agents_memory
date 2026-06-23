# Correctness Findings

Part of the [2026-06-17 production-readiness review](README.md). 17 findings (10 High, 5 Medium, 2 Low).
A recurring theme: **the test suites and the hardening modules cannot actually run** in this checkout
(absent imports, missing fixtures, no package wiring), so any green-looking coverage is illusory.

## High

### Tests/modules that cannot import or run (cluster)
The cache/A2A hardening + tests reference packages that don't exist here or aren't on the import path:
- **`test_a2a_integration.py` imports `extensions.a2a.{server,registry,client,models}`** — only `skills.py` exists; no `__init__.py`. Every test ERRORs at collection → zero coverage of the security-sensitive A2A ACL/auth path while appearing in the tree. (`:89,135,205,222,311`)
- **`test_vector_benchmark.py` imports `langchain_agent.vector_cache_v2`** (`EmbeddingProvider`, `VectorCache`) — no such module anywhere. (`:166,195,244,344,…`)
- **`langchain_agent.*` is not resolvable from repo root** — the modules live at `extensions/custom-services/langchain_agent/` (hyphenated dir, no `__init__.py`, no `pytest` pythonpath/conftest). Even the tests whose target *does* exist (`unified_cache`) fail to import. (`:414,462,550,658`)
- **`benchmark_runner` fixture is consumed by ~8 tests but never defined** — no conftest, no module fixture. Even with imports fixed, every test ERRORs `fixture not found`. (`:172,217,248,…`)
- **`error_handlers.py` does lazy `from langchain_agent.supabase_memory import …` / `ragflow_mcp import …` inside the handler** — absent here, so the **global exception handler itself raises `ImportError` while handling another error**, masking the original and producing an opaque failure on the hot path. (`:210-214,241-245`)

**Fix (shared):** add a `conftest.py`/`[tool.pytest.ini_options] pythonpath=extensions/custom-services` + `__init__.py` files (or make the package installable); ship the missing modules or `xfail/skip` with a tracking note; import exception classes once at module load guarded by `try/except ImportError`.

### `invalidate_pattern()` ignores its pattern and flushes the entire cache
`unified_cache.py:513-536` — accepts `pattern`/`namespace` but calls `l1.clear()`/`l2.clear()`, wiping **all** entries across all namespaces (incl. shared Redis), and returns the backend count, not entries invalidated. A routine single-key invalidation becomes a full cold-start + cross-tenant cache loss + thundering herd. → implement real `fnmatch`/`scan_iter` matching; until then rename to `clear_all`.

### Rate limiter claims distributed/Redis but is purely in-process
`rate_limit.py:1-12,47-214,412-542` — docstring advertises Redis-backed distributed limiting; there is no shared state. Under `--workers N`/multi-replica, the effective limit is **N×** configured, and per-IP limits are bypassable by hitting different workers — defeating the abuse/DoS protection. → implement a Redis limiter, or correct the docstring and divide limits / terminate at a shared gateway.

### `auto_commit.py` mis-parses `git status --porcelain`
`extensions/claude-code-skills/auto_commit.py:60-72,190-191` — `line.strip()` removes the leading status space, so ` M file.py` is miscounted as "staged" and `f[3:]` yields `ile.py` (mangled name). Commit messages and staged/untracked counts are wrong for any worktree-modified file. (Commit still happens via `git add .`; impact is on reporting.) → parse fixed-width `status=line[:2]; path=line[3:]`, or use `-z`.

### `demo_agent/sql/init.sql` uses MySQL-style inline `INDEX` — invalid Postgres
`extensions/testing/demo_agent/sql/init.sql:11-12,29-31` — inline `INDEX …` in `CREATE TABLE` is MySQL syntax; Postgres raises a syntax error. Mounted as a `pgvector/pg16` init script, it **aborts initialization**, so `agent_messages`/`a2a_call_log`/`agent_state` + seeds are never created → the whole `docker-compose.test.yml` stack is broken on a clean volume. → move to separate `CREATE INDEX IF NOT EXISTS …` after each table (as `scripts/init-db.sql` already does correctly).

## Medium

- **Unknown A2A action returns HTTP 200 `status="success"`** (`demo_agent/main.py:349`) — errors reported as successes; callers keying on status can't distinguish handled vs unsupported, masking integration bugs. → set `status="failed"` + non-2xx.
- **L3 vector cache is a no-op stub and is never consulted** (`unified_cache.py:259-287,348,401-419`) — `VectorCacheBackend.get/set` do nothing and `UnifiedCache.get/set` never touch L3 (default-enabled). The advertised semantic tier provides zero benefit; `l3_hits` is always 0. → implement & wire, or remove the tier and default `l3_enabled=False`.
- **`MemoryCacheBackend` eviction is soonest-expiry, not LRU** (`unified_cache.py:112-122`) — comment says "LRU" but it evicts by expiry timestamp and never tracks access. Hot short-TTL entries get evicted before cold long-TTL ones. → use `OrderedDict.move_to_end` or rename the policy.
- **`start_all.sh` runs `python -m langchain_agent` with no `__main__`/`__init__`** (`scripts/start_all.sh:117`) — expected given the absent core, but the script doesn't fail loudly; only a generic health ✗ + a stray traceback in `/tmp/agent.log`. → verify health and fail with the log contents.
- **HOST-mode MCP auth dereferences `experimental` without a None guard** (`ragflow/mcp/server/server.py:1906`) — `capabilities.experimental.get(...)` `AttributeError`s for clients that omit experimental caps, returning an opaque 500 instead of 401. → `getattr(..., 'experimental', None) or {}`.

## Low

- **`request_id` divergence + deprecated `datetime.utcnow()`** (`error_handlers.py:186,384-393,70`) — if an exception precedes the request-id middleware, the handler mints a fresh uuid, so the `X-Request-ID` header and error-body id diverge (breaks log correlation); `utcnow()` is deprecated/tz-naive. → set request_id at the outer edge (or reuse trace_id); use `datetime.now(timezone.utc)`.
- **Test asserts `/a2a/health` + `>=3` agents the demo server doesn't provide** (`test_a2a_integration.py:245,262`) — even if repointed at the demo server it would 404 (`/health` vs `/a2a/health`). → align route names; make the count data-driven.
