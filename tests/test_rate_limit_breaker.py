"""The per-route circuit breaker on a dead store (split from ``test_rate_limit.py``).

The breaker counts what the route answered, not only an exception that escaped it: the
platform's error handlers turn a dead store into 503 answers inside the app, which never reach
the breaker as exceptions. Counting exceptions alone, it never opened on a dead store.

The three tests here were moved from ``test_rate_limit.py`` with their bodies unchanged (that
file had grown past the 500-line rule).
"""

from __future__ import annotations

import asyncio
import importlib
import threading

import anyio
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from agents_memory.platform.error_handlers import add_error_handlers

rl = importlib.import_module("agents_memory.platform.rate_limit")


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
