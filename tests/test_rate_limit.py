"""Regression tests for the rate-limit / circuit-breaker scope fix.

Lane D2 of ``docs/plans/2026-10-03-review-lows-closure.md``; closes
``docs/issues/2026-09-29-rate-limit-circuit-breaker-scope.md`` and covers the
rate-limit test item of the test-suite-hygiene follow-up (this module had no
tests at all).

Historically the single ``CircuitBreaker`` wrapped ``call_next`` for every
route: any unhandled 500 from any route incremented one shared failure count
and eventually 503'd the whole service, including ``/health``.
``_state_history`` and the per-IP limiter table also grew without bound, and
state transitions went to ``print`` instead of the module logger.

These tests pin the fixed behavior end-to-end over HTTP (``TestClient``) plus
the bounded-growth invariants at unit level:

* a burst over the token-bucket capacity gets 429 + ``Retry-After``;
* requests below threshold pass;
* ``/health`` and ``/_internal/*`` never pass through a breaker;
* one route's failures cannot open the breaker for another route;
* ``_state_history`` and the IP limiter table stay within their caps;
* state transitions log via ``logging``, not ``print``.

REL-02 (Wave 3) pins the breaker table's bounded growth:

* parameterized paths collapse onto ONE template-keyed breaker
  (``/teams/111`` and ``/teams/222`` share ``/teams/{team_id}``);
* 404/unknown paths fall back safely to raw-path keys;
* the breaker table is an LRU capped at ``_MAX_ROUTE_BREAKERS``.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

rl = importlib.import_module("extensions.custom_services.langchain_agent.rate_limit")
tracing = importlib.import_module("extensions.custom_services.langchain_agent.tracing")


def _build_app(config: rl.MiddlewareConfig) -> FastAPI:
    """A tiny app with the rate-limit middleware and one always-failing route."""
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ok")
    def ok():
        return {"ok": True}

    @app.get("/flaky")
    def flaky():
        raise RuntimeError("simulated handler bug")

    rl.add_rate_limiting(app, config)
    return app


def _quiet_client(app: FastAPI) -> TestClient:
    """TestClient that surfaces wire responses instead of re-raised handler bugs."""
    return TestClient(app, raise_server_exceptions=False)


def _build_param_app(config: rl.MiddlewareConfig) -> tuple[FastAPI, rl.RateLimitMiddleware]:
    """A tiny app with one parameterized always-failing route (the REL-02 attack shape)."""
    app = FastAPI()

    @app.get("/teams/{team_id}")
    def team_detail(team_id: str):
        raise RuntimeError("simulated handler bug")

    middleware = rl.add_rate_limiting(app, config)
    return app, middleware


def test_burst_over_capacity_returns_429_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Token bucket starts at capacity; the request after that gets 429 + Retry-After."""
    monkeypatch.setenv("RATE_LIMIT_BURST_SIZE", "3")
    config = rl.MiddlewareConfig(
        rate_limit_enabled=True,
        rate_limit_per_second=0.1,  # negligible refill during the burst
        rate_limit_per_minute=1000,
        ip_limit_enabled=False,
    )
    client = _quiet_client(_build_app(config))

    for i in range(3):
        assert client.get("/ok").status_code == 200, f"request {i + 1} should pass"

    rejected = client.get("/ok")
    assert rejected.status_code == 429
    assert "retry-after" in rejected.headers
    assert rejected.json()["error"]["code"] == "RATE_LIMITED"


def test_below_threshold_requests_pass() -> None:
    """With a generous limit, consecutive requests are all served."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=True,
        rate_limit_per_second=1000.0,
        rate_limit_per_minute=1000,
        ip_limit_enabled=False,
    )
    client = _quiet_client(_build_app(config))

    for i in range(5):
        response = client.get("/ok")
        assert response.status_code == 200, f"request {i + 1} should pass"


def test_health_and_internal_routes_bypass_breaker() -> None:
    """A tripped breaker must not 503 /health or /_internal/* endpoints."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=1,
        ip_limit_enabled=False,
    )
    client = _quiet_client(_build_app(config))

    assert client.get("/flaky").status_code == 500  # trips the breaker
    assert client.get("/health").status_code == 200
    assert client.get("/_internal/rate_limit_stats").status_code == 200


def test_breaker_is_scoped_per_route_path() -> None:
    """Failures on /flaky open only the /flaky breaker; /ok keeps serving."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=2,
        ip_limit_enabled=False,
    )
    client = _quiet_client(_build_app(config))

    assert client.get("/flaky").status_code == 500
    assert client.get("/flaky").status_code == 500  # breaker now OPEN for /flaky

    tripped = client.get("/flaky")
    assert tripped.status_code == 503
    assert tripped.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert "retry-after" in tripped.headers

    assert client.get("/ok").status_code == 200


def test_parameterized_paths_share_one_template_breaker() -> None:
    """REL-02: concrete paths collapse onto the route template's single breaker —
    an attacker rotating /teams/<random> cannot mint one breaker per path."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=2,
        ip_limit_enabled=False,
    )
    app, middleware = _build_param_app(config)
    client = _quiet_client(app)

    assert client.get("/teams/111").status_code == 500
    assert client.get("/teams/222").status_code == 500  # same template breaker: count hits 2

    # A third distinct concrete path shares the now-OPEN template breaker.
    tripped = client.get("/teams/333")
    assert tripped.status_code == 503
    assert tripped.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert "retry-after" in tripped.headers

    assert list(middleware.circuit_breakers) == ["/teams/{team_id}"]


def test_unknown_paths_fall_back_to_raw_path_breakers() -> None:
    """REL-02: paths with no matching route (404) scope by raw path and still pass."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=1,
        ip_limit_enabled=False,
    )
    app, middleware = _build_param_app(config)
    client = _quiet_client(app)

    assert client.get("/ghost/1").status_code == 404
    assert client.get("/ghost/2").status_code == 404
    # Each distinct unknown path mints its own raw-path breaker (LRU-bounded).
    assert list(middleware.circuit_breakers) == ["/ghost/1", "/ghost/2"]


async def test_route_breaker_table_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """REL-02: the per-route breaker dict is an LRU capped at _MAX_ROUTE_BREAKERS."""
    monkeypatch.setattr(rl, "_MAX_ROUTE_BREAKERS", 3)
    middleware = rl.RateLimitMiddleware(
        rl.MiddlewareConfig(
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            ip_limit_enabled=False,
        )
    )

    keys = [f"/gone/{i}" for i in range(4)]
    for key in keys[:3]:
        middleware._get_breaker(key)
    assert list(middleware.circuit_breakers) == keys[:3]

    # Hit the oldest entry so /gone/1 becomes the eviction candidate.
    middleware._get_breaker(keys[0])
    assert list(middleware.circuit_breakers) == [keys[1], keys[2], keys[0]]

    # Table full: the new breaker evicts the least-recently-used one.
    middleware._get_breaker(keys[3])
    assert list(middleware.circuit_breakers) == [keys[2], keys[0], keys[3]]
    assert len(middleware.circuit_breakers) == 3


def test_breaker_scoping_falls_back_without_app() -> None:
    """Unit-constructed middleware (no app reference) scopes by raw path, no crash."""
    middleware = rl.RateLimitMiddleware(
        rl.MiddlewareConfig(
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            ip_limit_enabled=False,
        )
    )
    scope: dict[str, object] = {
        "type": "http",
        "method": "GET",
        "path": "/teams/111",
        "headers": [],
    }
    request = Request(scope)  # type: ignore[arg-type]
    assert middleware._resolve_breaker_scope(request) == "/teams/111"


async def test_state_history_is_bounded() -> None:
    """_state_history must not grow past its cap, however many transitions occur."""
    breaker = rl.CircuitBreaker(
        rl.CircuitBreakerConfig(failure_threshold=1, timeout=0.0, enabled=True),
        name="history-test",
    )

    async def failing():
        raise RuntimeError("boom")

    for _ in range(rl._STATE_HISTORY_MAX + 50):
        with pytest.raises(RuntimeError):
            await breaker.call(failing)

    assert len(breaker._state_history) == rl._STATE_HISTORY_MAX


async def test_ip_limiter_table_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The per-IP limiter dict must stay within its cap; a full table evicts, not refuses."""
    monkeypatch.setattr(rl, "_MAX_IP_LIMITERS", 5)
    middleware = rl.RateLimitMiddleware(
        rl.MiddlewareConfig(
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            ip_limit_enabled=True,
            ip_limit_per_minute=1000,
        )
    )

    for i in range(20):
        assert await middleware._check_ip_limit(f"198.51.100.{i}")

    assert len(middleware.ip_limiters) == 5
    # LRU keeps the five most recently seen IPs.
    assert list(middleware.ip_limiters) == [f"198.51.100.{i}" for i in range(15, 20)]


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

    forwarded = _request(
        {"X-Forwarded-For": "203.0.113.7, 10.1.2.3"}, ("10.1.2.3", 5000)
    )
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
    for name in ("rate_limit.py", "rate_limit_buckets.py", "circuit_breaker.py", "tracing.py", "tracing_models.py"):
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
    assert (cfg.rate_limit_per_second, cfg.rate_limit_per_minute, cfg.ip_limit_per_minute) == (40.0, 900, 600)
    for name in ("RATE_LIMIT_PER_SECOND", "RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_IP_PER_MINUTE"):
        monkeypatch.delenv(name)
    cfg = rl.MiddlewareConfig()
    assert (cfg.rate_limit_per_second, cfg.rate_limit_per_minute, cfg.ip_limit_per_minute) == (10.0, 100, 50)
