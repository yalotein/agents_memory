"""
Cache reliability regression tests (P5 reliability/ops).

These prove the *reliability* hardening of the L1/L2 cache module
(`extensions.custom_services.langchain_agent.unified_cache`), complementing the
behavioral checks in `tests/test_cache_correctness.py` and the env-config checks
in `tests/test_cache_config.py`:

  (1) rel-cache-locks-leak
      `UnifiedCache._locks` is a `weakref.WeakValueDictionary`, so a
      high-cardinality workload (many distinct keys) does NOT grow `_locks`
      without bound — entries are reclaimed once no caller holds the lock.
      The anti-stampede contract is preserved: concurrent gets of the SAME key
      still share a single lock instance.

  (2) rel-redis-error-visibility
      `RedisCacheBackend.get/set/delete/exists/clear/delete_pattern` no longer
      SILENTLY swallow Redis errors. On failure each one logs a warning,
      increments `self.errors`, and resets the connection (`_connected=False`,
      `_client=None`) so the next call reconnects — while still returning the
      safe fallback (miss/False/0) so callers do not crash.

Tests are async (pyproject sets asyncio_mode = "auto").
"""

import gc
import importlib
import logging

_uc = importlib.import_module("extensions.custom_services.langchain_agent.unified_cache")


# --------------------------------------------------------------------------- #
# (1) rel-cache-locks-leak: bounded _locks under high-cardinality workload     #
# --------------------------------------------------------------------------- #


async def test_locks_dict_does_not_grow_unbounded_high_cardinality():
    """Many distinct keys must NOT leave `_locks` growing without limit.

    Each `get(...)` with a fetch_func acquires a per-key lock for the duration of
    the call only. With a WeakValueDictionary, once the call returns and the local
    strong reference is dropped, the lock becomes collectable. After a GC pass the
    live-entry count must be far below the number of distinct keys touched.
    """
    cfg = _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    cache = _uc.UnifiedCache(cfg)

    n = 2000
    for i in range(n):
        # Distinct key each iteration -> would create n persistent locks under a
        # plain dict. fetch_func forces the anti-stampede lock path.
        await cache.get(f"key-{i}", fetch_func=lambda: "v", namespace="hc")

    gc.collect()

    # The weak map must not retain one live lock per distinct key. A plain dict
    # would hold ~n entries here; assert we are nowhere near that.
    assert len(cache._locks) < n // 10, (
        f"_locks grew to {len(cache._locks)} for {n} distinct keys (leak)"
    )


async def test_locks_use_weak_value_dictionary():
    """`_locks` must be a weakref map, not a plain dict (structural guarantee)."""
    import weakref

    cache = _uc.UnifiedCache(
        _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    )
    assert isinstance(cache._locks, weakref.WeakValueDictionary)


async def test_same_key_shares_one_lock_while_referenced():
    """Anti-stampede preserved: same key -> same lock while a ref is held."""
    cache = _uc.UnifiedCache(
        _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    )

    lock_a = cache._get_lock("k:shared")
    lock_b = cache._get_lock("k:shared")
    # While lock_a/lock_b hold strong refs, both calls return the SAME instance.
    assert lock_a is lock_b
    # A different key gets a different lock.
    assert cache._get_lock("k:other") is not lock_a


async def test_lock_reclaimed_after_reference_dropped():
    """Once no caller holds the lock, the weak entry is reclaimed on GC."""
    cache = _uc.UnifiedCache(
        _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    )

    lock = cache._get_lock("k:drop")
    assert "k:drop" in cache._locks  # live while we hold `lock`

    del lock
    gc.collect()

    # With the only strong ref gone, the weak map drops the entry.
    assert "k:drop" not in cache._locks


# --------------------------------------------------------------------------- #
# (2) rel-redis-error-visibility: failures are logged + counted + connection   #
#     reset, not silently swallowed.                                           #
# --------------------------------------------------------------------------- #


class _RaisingRedisClient:
    """Fake redis.asyncio client whose every op raises a connection error."""

    class _Boom(Exception):
        pass

    async def get(self, *a, **k):
        raise self._Boom("simulated redis get failure")

    async def setex(self, *a, **k):
        raise self._Boom("simulated redis setex failure")

    async def delete(self, *a, **k):
        raise self._Boom("simulated redis delete failure")

    async def exists(self, *a, **k):
        raise self._Boom("simulated redis exists failure")

    def scan_iter(self, *a, **k):
        """Return the async iterator shape used by redis.asyncio.scan_iter."""
        async def _iterate():
            raise self._Boom("simulated redis scan_iter failure")
            yield None  # Make this an async generator; the failure is deliberate.

        return _iterate()


def _make_backend_with_raising_client():
    """A RedisCacheBackend pre-wired to a raising fake client (no real I/O)."""
    backend = _uc.RedisCacheBackend(url="redis://unused:6379/0")
    backend._client = _RaisingRedisClient()
    backend._connected = True  # skip real _connect()
    return backend


async def test_redis_get_error_is_visible_and_resets_connection(caplog):
    """get(): logs a warning, increments errors, resets connection, returns miss."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        result = await backend.get("k")

    # Safe fallback (callers don't crash).
    assert result is None
    # Failure is now VISIBLE: counted...
    assert backend.errors == 1
    # ...logged with context...
    assert any("get" in r.getMessage() for r in caplog.records)
    assert any(r.levelno >= logging.WARNING for r in caplog.records)
    # ...and connection reset so the next call reconnects.
    assert backend._connected is False
    assert backend._client is None


async def test_redis_set_error_is_visible_and_resets_connection(caplog):
    """set(): logs, increments errors, resets connection, returns False."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        ok = await backend.set("k", {"a": 1})

    assert ok is False
    assert backend.errors == 1
    assert backend._connected is False
    assert backend._client is None
    assert any("set" in r.getMessage() for r in caplog.records)


async def test_redis_delete_error_is_visible_and_resets_connection(caplog):
    """delete(): logs, increments errors, resets connection, returns False."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        ok = await backend.delete("k")

    assert ok is False
    assert backend.errors == 1
    assert backend._connected is False
    assert backend._client is None
    assert any("delete" in r.getMessage() for r in caplog.records)


async def test_redis_exists_error_is_visible_and_resets_connection(caplog):
    """exists(): logs, increments errors, resets connection, returns False."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        ok = await backend.exists("k")

    assert ok is False
    assert backend.errors == 1
    assert backend._connected is False
    assert backend._client is None
    assert any("exists" in r.getMessage() for r in caplog.records)


async def test_redis_error_counter_accumulates_across_ops():
    """Repeated failures keep incrementing the visible error counter."""
    backend = _make_backend_with_raising_client()

    # First failure resets the connection. Re-wire a fresh raising client so the
    # next op reaches the try-body again (instead of re-running _connect()).
    await backend.get("k1")
    assert backend.errors == 1

    backend._client = _RaisingRedisClient()
    backend._connected = True
    await backend.set("k2", "v")
    assert backend.errors == 2


async def test_redis_clear_error_is_visible_and_resets_connection(caplog):
    """clear(): logs, increments errors, resets connection, returns False."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        ok = await backend.clear()

    assert ok is False
    assert backend.errors == 1
    assert backend._connected is False
    assert backend._client is None
    assert any("clear" in r.getMessage() for r in caplog.records)


async def test_redis_delete_pattern_error_is_visible_and_resets_connection(caplog):
    """delete_pattern(): logs, increments errors, resets connection, returns 0."""
    backend = _make_backend_with_raising_client()

    with caplog.at_level(logging.WARNING, logger=_uc.logger.name):
        deleted = await backend.delete_pattern("ns:*")

    assert deleted == 0
    assert backend.errors == 1
    assert backend._connected is False
    assert backend._client is None
    assert any("delete_pattern" in r.getMessage() for r in caplog.records)
