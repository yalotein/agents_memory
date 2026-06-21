"""
Cache / rate-limit environment-config regression tests.

Roadmap regression check (tool-env-config-cache-ratelimit):
  "CACHE_REDIS_URL override works AND unset -> original default preserved."

These tests are intentionally synchronous (no event loop required): they only
exercise config resolution and backend construction, never live Redis I/O.
"""

import importlib

import pytest

# Single source of truth for the importable hardening modules.
_uc = importlib.import_module(
    "extensions.custom_services.langchain_agent.unified_cache"
)

DEFAULT_REDIS_URL = "redis://localhost:6379/0"


# --------------------------------------------------------------------------- #
# CACHE_REDIS_URL: override + unset-preserves-default                          #
# --------------------------------------------------------------------------- #

def test_cache_redis_url_override(monkeypatch):
    """Setting CACHE_REDIS_URL overrides the effective URL everywhere."""
    custom = "redis://example.internal:6380/3"
    monkeypatch.setenv("CACHE_REDIS_URL", custom)

    # Backend default reads the single source at construction time.
    assert _uc.RedisCacheBackend().url == custom
    # Config default_factory reads the single source at instantiation time.
    assert _uc.UnifiedCacheConfig().l2_url == custom


def test_cache_redis_url_unset_preserves_default(monkeypatch):
    """UNSET CACHE_REDIS_URL -> original default is preserved."""
    monkeypatch.delenv("CACHE_REDIS_URL", raising=False)

    assert _uc.RedisCacheBackend().url == DEFAULT_REDIS_URL
    assert _uc.UnifiedCacheConfig().l2_url == DEFAULT_REDIS_URL
    # Sanity: module-level constant matches the documented default.
    assert _uc.DEFAULT_CACHE_REDIS_URL == DEFAULT_REDIS_URL


def test_cache_redis_url_explicit_arg_wins(monkeypatch):
    """An explicit url= argument is honored regardless of the env var."""
    monkeypatch.setenv("CACHE_REDIS_URL", "redis://from-env:6379/9")
    explicit = "redis://explicit:6379/1"
    assert _uc.RedisCacheBackend(url=explicit).url == explicit


# --------------------------------------------------------------------------- #
# L1 tunables: override + unset-preserves-default                             #
# --------------------------------------------------------------------------- #

def test_l1_tunables_override(monkeypatch):
    monkeypatch.setenv("CACHE_L1_MAX_SIZE", "4096")
    monkeypatch.setenv("CACHE_L1_TTL", "42")
    cfg = _uc.UnifiedCacheConfig()
    assert cfg.l1_max_size == 4096
    assert cfg.l1_ttl == 42


def test_l1_tunables_unset_preserves_default(monkeypatch):
    monkeypatch.delenv("CACHE_L1_MAX_SIZE", raising=False)
    monkeypatch.delenv("CACHE_L1_TTL", raising=False)
    cfg = _uc.UnifiedCacheConfig()
    assert cfg.l1_max_size == _uc.DEFAULT_L1_MAX_SIZE == 1000
    assert cfg.l1_ttl == _uc.DEFAULT_L1_TTL == 300


def test_l1_tunables_invalid_value_falls_back(monkeypatch):
    """Non-integer env values fall back to the default rather than crashing."""
    monkeypatch.setenv("CACHE_L1_MAX_SIZE", "not-a-number")
    monkeypatch.delenv("CACHE_L1_TTL", raising=False)
    cfg = _uc.UnifiedCacheConfig()
    assert cfg.l1_max_size == _uc.DEFAULT_L1_MAX_SIZE


# --------------------------------------------------------------------------- #
# rate_limit.py env-config (optional import: requires fastapi)                #
# --------------------------------------------------------------------------- #

_rl = pytest.importorskip(
    "extensions.custom_services.langchain_agent.rate_limit",
    reason="rate_limit imports fastapi at module load",
)


def test_rate_limit_override(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_SECOND", "25")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "250")
    monkeypatch.setenv("RATE_LIMIT_BURST_SIZE", "50")
    cfg = _rl.RateLimitConfig()
    assert cfg.requests_per_second == 25.0
    assert cfg.requests_per_minute == 250
    assert cfg.burst_size == 50


def test_rate_limit_unset_preserves_default(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_PER_SECOND", raising=False)
    monkeypatch.delenv("RATE_LIMIT_PER_MINUTE", raising=False)
    monkeypatch.delenv("RATE_LIMIT_BURST_SIZE", raising=False)
    cfg = _rl.RateLimitConfig()
    assert cfg.requests_per_second == _rl.DEFAULT_RATE_LIMIT_PER_SECOND == 10.0
    assert cfg.requests_per_minute == _rl.DEFAULT_RATE_LIMIT_PER_MINUTE == 100
    assert cfg.burst_size == _rl.DEFAULT_RATE_LIMIT_BURST == 20
