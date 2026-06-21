"""
Cache correctness regression tests (P2 make-it-run).

These prove the *behavioral* fixes to the L1/L2 cache hardening module
(`extensions.custom_services.langchain_agent.unified_cache`), as opposed to the
config-only checks already covered by `tests/test_cache_config.py`:

  (a) invalidate-pattern-real-match
      `UnifiedCache.invalidate_pattern` now performs real namespace + `*`
      wildcard matching and returns the count of *actually invalidated* keys —
      it no longer flushes the entire cache.

  (b) memory-cache-lru-or-rename
      `MemoryCacheBackend` evicts the least-recently-USED entry (OrderedDict +
      move_to_end), NOT the entry with the nearest expiry.

  (c) l3-stub-default-off
      The default `UnifiedCacheConfig` leaves L3 disabled, so a default
      `UnifiedCache` has `cache.l3 is None` (the L3 backend is a no-op stub).

Tests are async (pyproject sets asyncio_mode = "auto").
"""

import importlib

import pytest

_uc = importlib.import_module(
    "extensions.custom_services.langchain_agent.unified_cache"
)


# --------------------------------------------------------------------------- #
# (a) invalidate_pattern: matched-only invalidation + accurate count          #
# --------------------------------------------------------------------------- #

async def test_invalidate_pattern_invalidates_only_matched_keys():
    """Only keys matching `{namespace}:{pattern}` are removed; count is exact."""
    cfg = _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    cache = _uc.UnifiedCache(cfg)

    # Two keys that should match the "user:*" pattern in namespace "app"...
    await cache.set("user:1", "a", namespace="app")
    await cache.set("user:2", "b", namespace="app")
    # ...and three that should NOT (different prefix / different namespace).
    await cache.set("post:1", "c", namespace="app")
    await cache.set("user:1", "z", namespace="other")  # different namespace

    invalidated = await cache.invalidate_pattern("user:*", namespace="app")

    # Exactly the two app/user:* keys were invalidated -> count == 2 (NOT a flush).
    assert invalidated == 2

    # Matched keys are gone.
    assert (await cache.get("user:1", namespace="app")).hit is False
    assert (await cache.get("user:2", namespace="app")).hit is False

    # Non-matching keys survive (proves it was not a full clear()).
    assert (await cache.get("post:1", namespace="app")).hit is True
    assert (await cache.get("user:1", namespace="other")).hit is True


async def test_invalidate_pattern_no_match_returns_zero():
    """A pattern that matches nothing returns 0 and leaves the cache intact."""
    cfg = _uc.UnifiedCacheConfig(l1_enabled=True, l2_enabled=False, l3_enabled=False)
    cache = _uc.UnifiedCache(cfg)

    await cache.set("user:1", "a", namespace="app")

    invalidated = await cache.invalidate_pattern("nomatch:*", namespace="app")

    assert invalidated == 0
    assert (await cache.get("user:1", namespace="app")).hit is True


async def test_memory_backend_delete_matching_predicate():
    """The L1 helper deletes exactly the predicate-matched keys and counts them."""
    backend = _uc.MemoryCacheBackend(max_size=10)
    await backend.set("a:1", 1)
    await backend.set("a:2", 2)
    await backend.set("b:1", 3)

    deleted = await backend.delete_matching(lambda k: k.startswith("a:"))

    assert deleted == 2
    assert await backend.get("a:1") is None
    assert await backend.get("a:2") is None
    assert await backend.get("b:1") == 3


# --------------------------------------------------------------------------- #
# (b) MemoryCacheBackend: TRUE LRU eviction (by recency of use, not expiry)    #
# --------------------------------------------------------------------------- #

async def test_lru_evicts_least_recently_used_not_by_expiry():
    """
    With a full cache, eviction must remove the least-recently-USED entry.

    Setup defeats an expiry-based heuristic: the *first-inserted* key "a" is
    given the LONGEST TTL (farthest expiry). A min-by-expiry evictor would keep
    "a"; a true LRU evictor drops "a" because it becomes the least recently used
    after we touch it and then access the others.
    """
    backend = _uc.MemoryCacheBackend(max_size=2)

    # "a" has the farthest expiry (would be kept by a min-expiry evictor).
    await backend.set("a", 1, ttl=10_000)
    await backend.set("b", 2, ttl=10)  # nearest expiry

    # Access "b" so it becomes most-recently-used; "a" is now LRU.
    assert await backend.get("b") == 2

    # Inserting a third key forces one eviction. True LRU drops "a".
    await backend.set("c", 3, ttl=10)

    assert await backend.get("a") is None        # evicted (LRU), despite long TTL
    assert await backend.get("b") == 2           # survived (recently used)
    assert await backend.get("c") == 3           # newly inserted


async def test_lru_get_refreshes_recency():
    """`get` must move an entry to MRU (move_to_end) so it is not evicted next."""
    backend = _uc.MemoryCacheBackend(max_size=2)

    await backend.set("x", 1, ttl=1000)
    await backend.set("y", 2, ttl=1000)

    # Touch "x" -> "x" becomes MRU, "y" becomes LRU.
    assert await backend.get("x") == 1

    # Insert "z": LRU ("y") is evicted, "x" is preserved.
    await backend.set("z", 3, ttl=1000)

    assert await backend.get("x") == 1
    assert await backend.get("y") is None
    assert await backend.get("z") == 3


async def test_lru_get_stats_shape_preserved():
    """get_stats keeps its documented keys after the OrderedDict rewrite."""
    backend = _uc.MemoryCacheBackend(max_size=5)
    await backend.set("k", "v")
    await backend.get("k")        # hit
    await backend.get("missing")  # miss

    stats = backend.get_stats()
    assert stats["type"] == "memory"
    assert stats["size"] == 1
    assert stats["max_size"] == 5
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["hit_rate"] == pytest.approx(0.5)


# --------------------------------------------------------------------------- #
# (c) L3 default-off: default config -> cache.l3 is None                       #
# --------------------------------------------------------------------------- #

async def test_default_config_l3_disabled():
    """Default UnifiedCacheConfig leaves the (no-op stub) L3 backend off."""
    assert _uc.UnifiedCacheConfig().l3_enabled is False


async def test_default_cache_l3_is_none():
    """A default UnifiedCache has no L3 backend instance."""
    cache = _uc.UnifiedCache()  # default config
    assert cache.l3 is None


async def test_l3_enabled_opt_in_still_constructs_backend():
    """Explicit opt-in still wires the (stub) backend, proving the gate works."""
    cfg = _uc.UnifiedCacheConfig(l3_enabled=True)
    cache = _uc.UnifiedCache(cfg)
    assert cache.l3 is not None
    assert isinstance(cache.l3, _uc.VectorCacheBackend)
