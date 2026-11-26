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

import asyncio
import importlib
import threading

import anyio
import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from agents_memory.platform.error_handlers import add_error_handlers

rl = importlib.import_module("agents_memory.platform.rate_limit")
tracing = importlib.import_module("agents_memory.platform.tracing")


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

    @app.get("/_internal/info")
    def internal_info():
        return {"ok": True}

    @app.get("/me")
    def me(request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or token.strip() != "good":
            raise HTTPException(401)
        request.state.authenticated = True  # what require_live_principal sets
        return {"ok": True}

    @app.post("/redeem")
    def redeem():  # like /auth/password: never reads Authorization, refuses a bad token with 400
        raise HTTPException(400)

    @app.get("/ready")
    def ready():
        return {"status": "ready"}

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
    assert client.get("/_internal/info").status_code == 200


def test_limiter_statistics_have_no_route() -> None:
    """MSEC-09: per-caller counters are not served to anyone; tests read middleware.get_stats()."""
    client = _quiet_client(_build_app(rl.MiddlewareConfig(ip_limit_per_minute=1)))
    assert client.get("/_internal/rate_limit_stats").status_code == 404


def test_platform_probes_are_never_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    """MCQ-01 / R7: with the shipped defaults the 30th fast /health was 429; probes are exempt now."""
    for name in (
        "RATE_LIMIT_PER_SECOND",
        "RATE_LIMIT_PER_MINUTE",
        "RATE_LIMIT_BURST_SIZE",
        "RATE_LIMIT_IP_PER_MINUTE",
    ):
        monkeypatch.delenv(name, raising=False)
    from agents_memory.platform.app import create_app

    client = TestClient(create_app())
    assert [client.get("/health").status_code for _ in range(100)] == [200] * 100


def test_limits_count_callers_not_places() -> None:
    """Two credentials behind one address get two budgets; bearers refused with 401 are charged to the address,
    so inventing bearers cannot dodge the per-address limit."""
    client = _quiet_client(
        _build_app(rl.MiddlewareConfig(circuit_breaker_enabled=False, ip_limit_per_minute=3))
    )
    assert (
        rl.MiddlewareConfig().rate_limit_enabled is False
    )  # the shared bucket is off unless configured
    for _ in range(3):
        assert client.get("/me", headers={"Authorization": "Bearer good"}).status_code == 200
    assert client.get("/me", headers={"Authorization": "Bearer good"}).json()["error"][
        "details"
    ] == {"limit_type": "credential"}
    assert client.get("/ok").status_code == 200  # the address still has its own budget
    for _ in range(2):
        assert client.get("/me", headers={"Authorization": "Bearer other"}).status_code == 401
    # The address spent its budget on three refused bearers: a fresh invented one is refused before auth.
    assert client.get("/me", headers={"Authorization": "Bearer fresh"}).json()["error"][
        "details"
    ] == {"limit_type": "ip"}
    assert client.get("/ok").status_code == 429


def test_bearer_variants_share_one_budget_and_unauthenticated_bearers_charge_the_address() -> None:
    """F1: case and spacing variants of one token are one budget; a bearer that did not authenticate is charged
    to the address even when the route answers 400, not 401."""
    client = _quiet_client(
        _build_app(rl.MiddlewareConfig(circuit_breaker_enabled=False, ip_limit_per_minute=3))
    )
    for header in ("Bearer good", "bearer good", "BEARER  good", "BeArEr good"):
        client.get("/me", headers={"Authorization": header})
    assert client.get("/me", headers={"Authorization": "Bearer good"}).json()["error"][
        "details"
    ] == {"limit_type": "credential"}
    assert [
        client.post("/redeem", headers={"Authorization": f"Bearer x{i}"}).status_code
        for i in range(4)
    ] == [400, 400, 400, 429]
    assert client.get("/ok").status_code == 429


def test_ready_is_limited_for_untrusted_callers() -> None:
    """/ready queries the database: only loopback and trusted proxies probe it without a limit."""
    config = rl.MiddlewareConfig(circuit_breaker_enabled=False, ip_limit_per_minute=2)
    probe = TestClient(_build_app(config), client=("127.0.0.1", 5000))
    assert [probe.get("/ready").status_code for _ in range(5)] == [200] * 5
    public = _quiet_client(_build_app(config))
    assert [public.get("/ready").status_code for _ in range(3)] == [200, 200, 429]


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


def _build_answering_app(config: rl.MiddlewareConfig) -> FastAPI:
    """A tiny app with the platform's real error handlers: its route raises a store error, which
    they turn into a 503 answer inside the app, so nothing escapes to the breaker as an exception."""
    app = FastAPI()

    @app.get("/me")
    def me():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    @app.get("/missing")
    def missing():
        raise HTTPException(404)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    add_error_handlers(app)
    rl.add_rate_limiting(app, config)
    return app


def test_a_route_that_answers_5xx_opens_its_breaker() -> None:
    """The breaker counts what the route answered: five 503 answers, and the sixth request is
    refused with ``circuit_open``. Counting exceptions alone, it never opened on a dead store."""
    config = rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=5,
        ip_limit_enabled=False,
    )
    client = TestClient(_build_answering_app(config))

    assert [client.get("/me").status_code for _ in range(5)] == [503] * 5

    tripped = client.get("/me")
    assert tripped.status_code == 503
    assert tripped.json()["error"]["details"]["reason"] == "circuit_open"
    assert "retry-after" in tripped.headers
    assert client.get("/ok").status_code == 200  # still that one route's breaker
    assert client.get("/missing").status_code == 404  # a 4xx answer is not a failure


def test_the_wired_app_fails_fast_once_a_route_breaker_is_open(monkeypatch) -> None:
    """``/am/v1/me`` with any bearer while the store is dead: after five 503 answers the route
    answers ``circuit_open`` at once instead of waiting out the store again."""
    from agents_memory.platform import app as app_module

    def dead_store():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(app_module, "_db_engine", dead_store)
    client = TestClient(app_module.create_app())
    bearer = {"Authorization": "Bearer sk_am_" + "x" * 43}  # a throwaway; the store never answers

    answers = [client.get("/am/v1/me", headers=bearer) for _ in range(5)]
    assert [r.status_code for r in answers] == [503] * 5
    assert {r.json()["error"]["code"] for r in answers} == {"STORE_UNAVAILABLE"}

    refused = client.get("/am/v1/me", headers=bearer)
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert refused.json()["error"]["details"]["reason"] == "circuit_open"
    assert client.get("/health").status_code == 200


async def test_the_liveness_probe_does_not_wait_behind_a_dead_store(monkeypatch) -> None:
    """A first burst is admitted before the breaker can open, and each of its requests holds a
    worker thread until the store answers. ``/health`` takes no thread, so it answers at once."""
    from agents_memory.platform import app as app_module

    release, lock = threading.Event(), threading.Lock()
    held = 0

    def dead_store():
        nonlocal held
        with lock:
            held += 1
        release.wait(30)  # until the test ends: the store that never answers
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(app_module, "_db_engine", dead_store)
    app = app_module.create_app()
    bearer = {"Authorization": "Bearer sk_am_" + "x" * 43}  # a throwaway; the store never answers
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        tokens = anyio.to_thread.current_default_thread_limiter().total_tokens
        stuck = [
            asyncio.create_task(client.get("/am/v1/me", headers=bearer)) for _ in range(tokens)
        ]
        try:
            for _ in range(500):  # until every worker thread waits on the store
                if held >= tokens:
                    break
                await asyncio.sleep(0.01)
            assert held >= tokens
            health = await asyncio.wait_for(client.get("/health"), 5)
            assert health.status_code == 200 and health.json() == {
                "status": "ok",
                "service": "langchain-agent",
            }
        finally:
            release.set()
            answers = await asyncio.gather(*stuck)
    assert {r.status_code for r in answers} == {503}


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


def test_live_principal_marks_the_request_authenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the mark every signed-in request would also spend its address's budget."""
    from fastapi import Depends

    from agents_memory.auth.apikey import Identity
    from agents_memory.platform.auth import live_principal

    monkeypatch.setattr(
        live_principal, "_resolve_key", lambda credential: Identity(tenant="u1", user="u1")
    )
    app = FastAPI()

    @app.get("/who")
    def who(auth=Depends(live_principal.require_live_principal)):
        return {"ok": True}

    rl.add_rate_limiting(
        app, rl.MiddlewareConfig(circuit_breaker_enabled=False, ip_limit_per_minute=2)
    )
    client = _quiet_client(app)
    assert [
        client.get("/who", headers={"Authorization": f"Bearer sk_am_k{i}"}).status_code
        for i in range(3)
    ] == [200] * 3
    assert (
        client.get("/ok").status_code == 404
    )  # the address budget is untouched: no route, not 429
