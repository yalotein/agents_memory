"""Rate-limit tests split from ``tests/test_rate_limit.py``: client-IP resolution
(trusted-proxy ``X-Forwarded-For``), the per-IP limiter table, logging, and the
env-driven limits. The module docstring there describes the overall fix.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

rl = importlib.import_module("agents_memory.platform.rate_limit")
tracing = importlib.import_module("agents_memory.platform.tracing")


def _request(headers: dict[str, str], client: tuple[str, int] | None) -> Request:
    """Build a Starlette Request with controlled headers and transport peer."""
    scope: dict[str, object] = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    if client is not None:
        scope["client"] = client
    return Request(scope)  # type: ignore[arg-type]


def _make_middleware(trusted_proxies: tuple[str, ...] = ()) -> rl.RateLimitMiddleware:
    return rl.RateLimitMiddleware(
        rl.MiddlewareConfig(
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            ip_limit_enabled=True,
            trusted_proxies=trusted_proxies,
        )
    )


def test_forged_xff_ignored_when_peer_not_in_allowlist() -> None:
    """AI-01: with an empty allowlist (the default), spoofed proxy headers must lose
    to the transport peer — otherwise any client rotates XFF to dodge the throttle."""
    middleware = _make_middleware()
    request = _request(
        {"X-Forwarded-For": "203.0.113.99", "X-Real-IP": "203.0.113.98"},
        ("198.51.100.7", 1234),
    )
    assert middleware._get_client_ip(request) == "198.51.100.7"


def test_xff_honored_when_peer_in_allowlist() -> None:
    """Behind a trusted proxy (CIDR entry), XFF/X-Real-IP identify the real client."""
    middleware = _make_middleware(trusted_proxies=("10.0.0.0/8",))

    forwarded = _request({"X-Forwarded-For": "203.0.113.7, 10.1.2.3"}, ("10.1.2.3", 5000))
    assert middleware._get_client_ip(forwarded) == "203.0.113.7"

    real_ip = _request({"X-Real-IP": "203.0.113.8"}, ("10.1.2.3", 5000))
    assert middleware._get_client_ip(real_ip) == "203.0.113.8"

    # No proxy header at all → fall back to the peer itself.
    bare = _request({}, ("10.1.2.3", 5000))
    assert middleware._get_client_ip(bare) == "10.1.2.3"


def test_trusted_proxy_plain_ip_entry() -> None:
    """A plain-IP allowlist entry matches only that exact peer."""
    middleware = _make_middleware(trusted_proxies=("10.1.2.3",))

    trusted = _request({"X-Forwarded-For": "203.0.113.7"}, ("10.1.2.3", 5000))
    assert middleware._get_client_ip(trusted) == "203.0.113.7"

    untrusted = _request({"X-Forwarded-For": "203.0.113.7"}, ("10.1.2.4", 5000))
    assert middleware._get_client_ip(untrusted) == "10.1.2.4"


def test_trusted_proxies_env_var_wires_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """AGENT_TRUSTED_PROXIES feeds MiddlewareConfig.trusted_proxies (comma-separated)."""
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "10.0.0.0/8, 192.168.1.1,, ")
    config = rl.MiddlewareConfig()
    assert config.trusted_proxies == ("10.0.0.0/8", "192.168.1.1")


def test_unparsable_allowlist_entry_is_skipped() -> None:
    """A garbage allowlist entry must not crash IP resolution."""
    middleware = _make_middleware(trusted_proxies=("bogus-entry",))
    request = _request({"X-Forwarded-For": "203.0.113.7"}, ("198.51.100.7", 1234))
    assert middleware._get_client_ip(request) == "198.51.100.7"


def test_missing_client_falls_back_to_unknown() -> None:
    """request.client is None → 'unknown', even behind a configured proxy."""
    middleware = _make_middleware(trusted_proxies=("10.0.0.0/8",))
    request = _request({"X-Forwarded-For": "203.0.113.7"}, None)
    assert middleware._get_client_ip(request) == "unknown"


async def test_ip_table_full_evicts_oldest_and_allows_new_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AI-01 self-DoS half: a full table evicts the least-recently-used IP and the
    new IP is served — never 429-by-table-full."""
    monkeypatch.setattr(rl, "_MAX_IP_LIMITERS", 3)
    middleware = _make_middleware()

    for ip in ("198.51.100.1", "198.51.100.2", "198.51.100.3"):
        assert await middleware._check_ip_limit(ip)
    assert list(middleware.ip_limiters) == [
        "198.51.100.1",
        "198.51.100.2",
        "198.51.100.3",
    ]

    # Touch .1 so .2 becomes the oldest entry.
    assert await middleware._check_ip_limit("198.51.100.1")
    assert list(middleware.ip_limiters) == [
        "198.51.100.2",
        "198.51.100.3",
        "198.51.100.1",
    ]

    # New IP when full: .2 evicted, new IP allowed, table stays at the cap.
    assert await middleware._check_ip_limit("198.51.100.4")
    assert list(middleware.ip_limiters) == [
        "198.51.100.3",
        "198.51.100.1",
        "198.51.100.4",
    ]
    assert len(middleware.ip_limiters) == 3


async def test_evicted_ip_returning_gets_fresh_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An evicted IP that returns starts with a brand-new limiter (empty window),
    not the quota-consumed state it was evicted with."""
    monkeypatch.setattr(rl, "_MAX_IP_LIMITERS", 2)
    middleware = _make_middleware()
    middleware.config.ip_limit_per_minute = 1

    assert await middleware._check_ip_limit("198.51.100.1")
    # Same window: the per-minute quota of 1 is now consumed.
    assert not await middleware._check_ip_limit("198.51.100.1")
    assert await middleware._check_ip_limit("198.51.100.2")

    # Table full → inserting .3 evicts .1 (least recently used).
    assert await middleware._check_ip_limit("198.51.100.3")
    assert "198.51.100.1" not in middleware.ip_limiters

    # .1 returns with a fresh limiter: allowed again, not pinned at quota 0.
    assert await middleware._check_ip_limit("198.51.100.1")


def test_spoofed_xff_does_not_mint_per_ip_limiters_end_to_end() -> None:
    """HTTP-level regression for AI-01: rotating forged XFF must not bypass the
    per-IP throttle when no trusted proxy is configured."""
    app = FastAPI()

    @app.get("/ok")
    def ok():
        return {"ok": True}

    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=False,
        ip_limit_enabled=True,
        ip_limit_per_minute=3,
    )
    middleware = rl.add_rate_limiting(app, config)
    client = TestClient(app, raise_server_exceptions=False)

    for i in range(3):
        response = client.get("/ok", headers={"X-Forwarded-For": f"203.0.113.{i}"})
        assert response.status_code == 200, f"request {i + 1} should pass"

    # All three spoofed XFFs collapsed onto the single transport-peer limiter.
    assert list(middleware.ip_limiters) == ["testclient"]

    rejected = client.get("/ok", headers={"X-Forwarded-For": "203.0.113.99"})
    assert rejected.status_code == 429
    assert rejected.json()["error"]["details"]["limit_type"] == "ip"


def test_state_transition_logs_via_module_logger(capsys: pytest.CaptureFixture) -> None:
    """Transitions go to the logging framework, not stdout."""
    breaker = rl.CircuitBreaker(
        rl.CircuitBreakerConfig(failure_threshold=1, timeout=0.0), name="logger-test"
    )

    async def failing():
        raise RuntimeError("boom")

    async def run():
        for _ in range(3):
            with pytest.raises(RuntimeError):
                await breaker.call(failing)

    import asyncio

    asyncio.run(run())

    assert "[CircuitBreaker" not in capsys.readouterr().out


def test_rate_limit_override(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_SECOND", "25")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "250")
    monkeypatch.setenv("RATE_LIMIT_BURST_SIZE", "50")
    cfg = rl.RateLimitConfig()
    assert cfg.requests_per_second == 25.0
    assert cfg.requests_per_minute == 250
    assert cfg.burst_size == 50


def test_rate_limit_unset_preserves_default(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_PER_SECOND", raising=False)
    monkeypatch.delenv("RATE_LIMIT_PER_MINUTE", raising=False)
    monkeypatch.delenv("RATE_LIMIT_BURST_SIZE", raising=False)
    cfg = rl.RateLimitConfig()
    assert cfg.requests_per_second == rl.DEFAULT_RATE_LIMIT_PER_SECOND == 10.0
    assert cfg.requests_per_minute == rl.DEFAULT_RATE_LIMIT_PER_MINUTE == 100
    assert cfg.burst_size == rl.DEFAULT_RATE_LIMIT_BURST == 20


def test_hardening_modules_bounded_and_dead_code_gone():
    pkg = Path(rl.__file__).parent
    for name in (
        "rate_limit.py",
        "rate_limit_buckets.py",
        "circuit_breaker.py",
        "tracing.py",
        "tracing_models.py",
    ):
        assert len((pkg / name).read_text().splitlines()) <= 500, name
    assert not any(hasattr(rl, n) for n in ("rate_limit", "circuit_breaker", "main"))
    assert not any(hasattr(tracing, n) for n in ("traced", "span", "async_span", "main"))
    assert rl.CircuitBreaker.__module__.endswith(".circuit_breaker")
    assert tracing.Span.__module__.endswith(".tracing_models")


def test_middleware_limits_follow_env(monkeypatch):
    """The platform middleware honours the env knobs (they were dead: MiddlewareConfig hardcoded them)."""
    monkeypatch.setenv("RATE_LIMIT_PER_SECOND", "40")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "900")
    monkeypatch.setenv("RATE_LIMIT_IP_PER_MINUTE", "600")
    cfg = rl.MiddlewareConfig()
    assert (cfg.rate_limit_per_second, cfg.rate_limit_per_minute, cfg.ip_limit_per_minute) == (
        40.0,
        900,
        600,
    )
    for name in ("RATE_LIMIT_PER_SECOND", "RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_IP_PER_MINUTE"):
        monkeypatch.delenv(name)
    cfg = rl.MiddlewareConfig()
    assert (cfg.rate_limit_per_second, cfg.rate_limit_per_minute, cfg.ip_limit_per_minute) == (
        10.0,
        100,
        50,
    )
