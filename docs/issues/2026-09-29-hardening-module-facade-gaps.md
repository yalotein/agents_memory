# Hardening modules (cache / tracing / error handlers) are façade-grade, not production-grade

## Status: RESOLVED (rescue P1-5)

The 2026-10-03 resolution below left the dead `SUPABASE_*` / `RAGFLOW_*` error
mappings and the unwired `unified_cache` module in place (CODE-06). Rescue P1-5
(2026-11-20) deleted both, made the error envelope text English, and removed the
`redis` dev dependency; the cache tests named below were deleted with the module.

### Earlier resolution 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

D1 (cache + app facades) scope, all verified green on 2026-10-03:

- `RedisCacheBackend.clear` / `.delete_pattern` failures now route through
  `_record_failure` (warning log + `errors` +1 + connection reset), keeping the
  `False`/`0` safe fallbacks — mirrors `get/set/delete/exists`. Evidence: two new
  fake-client tests in `tests/test_cache_reliability.py`
  (`test_redis_clear_error_is_visible_and_resets_connection`,
  `test_redis_delete_pattern_error_is_visible_and_resets_connection`), red before
  the fix, green after; 28 cache tests pass.
- `UnifiedCache.stats` carries an explicit no-lock comment documenting the
  single-event-loop intent (`unified_cache.py`, `self.stats` block).
- `app.py` `_db_engine` / `_memory_repo` keep their function-object cache (the
  storage the existing extension tests reset via `monkeypatch.delattr(...,
  raising=False)`) but now go through typed `vars(...)` lookups — all 4
  `type: ignore`s dropped; `_memory_repo` injects the shared engine via
  `MemoryRepo(engine=_db_engine())`, collapsing the double pool (repo `dispose()`
  now reachable). Deviation from the lane brief: literal module-level `_ENGINE`/
  `_REPO` globals were tried first and broke `test_provision_key_returns_500_when_
  dsn_is_unset` / `test_list_keys_returns_500_when_dsn_is_unset` in
  DSN-configured environments (those tests live in files outside lane ownership),
  so the minimal compatible design was chosen.
- `docs/architecture/agent-services.md:34` corrected: L1 eviction IS true LRU via
  `OrderedDict` (`move_to_end` on hit, `popitem(last=False)` at capacity,
  `unified_cache.py:110-205`). `invalidate_pattern` already applies
  `{namespace}:{pattern}` filtering (`unified_cache.py:613-631`) — issue body was
  stale on both points.

Verification: `.venv/bin/python -m pytest tests -q` green; full default suite
(`pytest -q`, includes `extensions/custom_services/langchain_agent`) 42/42 green
in a DSN-configured environment; `ruff check` clean on touched files.

Carve-outs (no code, recorded for closeout): L3 `VectorCacheBackend` stub stays —
fate decision (delete vs `component-status.md` 📐) reserved for closeout; OTel
exporter remains owner-gated. Out of D1 scope, tracked elsewhere in the plan:
`tracing` exporter, `error_handlers` `utcnow()` (other lanes).

---

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[framework-design F8](../review/2026-09-04-codespace-review/framework-design.md),
[code-quality #6, #7, #8, #10](../review/2026-09-04-codespace-review/code-quality.md),
[ai-agent-design F10](../review/2026-09-04-codespace-review/ai-agent-design.md),
[performance #8](../review/2026-09-04-codespace-review/performance-scalability.md) (cache/breaker-history/engine parts).

## What is wrong

`extensions/custom_services/langchain_agent/{unified_cache,tracing,error_handlers,app}.py`
carry small silent divergences from the stated architecture, all verified still present on
2026-09-29:

- `VectorCacheBackend` is an admitted no-op stub (`unified_cache.py:354-382`; `get` returns
  `None`, `set` returns `True`), gated off by default but still occupying an interface
  slot and tracking `l3_hits` that can never occur.
- `invalidate_pattern` ignores the pattern's namespace semantics and clears matching keys
  broadly; L1 eviction is smallest-expiry, not LRU (`agent-services.md` documents this).
- `RedisCacheBackend.clear` / `.delete_pattern` swallow exceptions and return `False`/`0`
  (`unified_cache.py:305-341`) while every other method routes failures through
  `_record_failure` — the failure-visibility design is not followed by these two.
- `UnifiedCache.stats` is incremented without a lock (`unified_cache.py:449-455,515-531`).
- Tracing has **no exporter** — finished spans are emitted as INFO log records carrying the
  entire serialized span tree (`tracing.py:309-327`); spans die with the process.
- `error_handlers.py:71` still uses deprecated `datetime.utcnow().isoformat()` in the
  error timestamp every client sees.
- `app.py` `_db_engine` caches the engine on the function object (`app.py:69-90`) — defeats
  type checkers (two `# type: ignore`s), no `dispose()` hook, and is a **second pool** to
  the same Postgres beside `MemoryRepo`'s engine.

## Risk

Low for the single-operator pilot — every gap is honestly documented in code. The danger
is silent divergence accumulating in exactly the modules the absent orchestrator will
inherit, plus failure-invisibility in the Redis backend if L2 is ever enabled.

## Bounded fix prompt

One small pass over the four files: route `clear`/`delete_pattern` failures through
`_record_failure`; replace `datetime.utcnow()` with `datetime.now(timezone.utc)`; move the
engine onto a module-level holder (or share `MemoryRepo`'s engine) and drop the
`type: ignore`s; add a lock (or document single-loop intent) around `stats`; either
implement `invalidate_pattern` namespace filtering + LRU eviction or correct the docstring
to say what it actually does; decide the fate of the L3 vector-cache slot (delete the
stub or track it in `component-status.md` as 📐).

## Acceptance checks

- `ruff check .` and the unit suite stay green.
- A Redis-failure test asserts `clear`/`delete_pattern` failures are recorded (counter or
  log), consistent with the other methods.
- No `datetime.utcnow()` remains in repo-authored code (`grep -rn "utcnow()" extensions/ scripts/`).
