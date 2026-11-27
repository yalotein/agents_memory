"""The per-route circuit breaker on a dead store (split from ``test_rate_limit.py``).

A failure is a route's dead-store answer or an exception that escapes it. The answer is rendered
inside the app by the platform's error handlers, which never reach the breaker as exceptions, so
the breaker judges it by its code (``STORE_UNAVAILABLE``), never by its status: counting 5xx, five
requests of one caller with a body the parser cannot take closed the sign-in route for everyone,
and an unset mail service closed the link routes.

The first three tests were moved from ``test_rate_limit.py`` with their bodies unchanged (that
file had grown past the 500-line rule); the first keeps its dead-store assertions under a name
that states the rule.
"""

from __future__ import annotations

import asyncio
import importlib
import threading
from types import SimpleNamespace

import anyio
import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from agents_memory.memory import accounts, mail
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.web_api import create_tools_router
from agents_memory.platform.error_handlers import add_error_handlers

rl = importlib.import_module("agents_memory.platform.rate_limit")

BEARER = {"Authorization": "Bearer sk_am_" + "x" * 43}  # a throwaway; the store never answers
DEAD_STORE = (503, "STORE_UNAVAILABLE")


def _dead_store():
    raise OperationalError("SELECT 1", {}, Exception("connection refused"))


def _config() -> rl.MiddlewareConfig:
    return rl.MiddlewareConfig(
        rate_limit_enabled=False,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=5,
        ip_limit_enabled=False,
    )


def _build_answering_app(config: rl.MiddlewareConfig) -> FastAPI:
    """A tiny app with the platform's real error handlers: its routes raise errors, which they
    turn into answers inside the app, so nothing escapes to the breaker as an exception."""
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

    @app.get("/unconfigured")
    def unconfigured():  # the host's state, answered to every caller of the link routes
        raise mail.MailNotConfigured("mail is not configured")

    @app.get("/broken")
    def broken():  # a tool's own failure, rendered as its envelope
        raise MemoryError(code=MemoryErrorCode.INTERNAL_ERROR)

    @app.get("/refused")
    def refused():  # FastAPI's own answer to a body it could not parse
        raise HTTPException(400, "There was an error parsing the body")

    add_error_handlers(app)
    rl.add_rate_limiting(app, config)
    return app


def test_a_route_that_answers_a_dead_store_opens_its_breaker() -> None:
    """The breaker counts what the route answered: five 503 answers, and the sixth request is
    refused with ``circuit_open``. Counting exceptions alone, it never opened on a dead store."""
    config = _config()
    client = TestClient(_build_answering_app(config))

    assert [client.get("/me").status_code for _ in range(5)] == [503] * 5

    tripped = client.get("/me")
    assert tripped.status_code == 503
    assert tripped.json()["error"]["details"]["reason"] == "circuit_open"
    assert "retry-after" in tripped.headers
    assert client.get("/ok").status_code == 200  # still that one route's breaker
    assert client.get("/missing").status_code == 404  # a 4xx answer is not a failure


@pytest.mark.parametrize(
    ("path", "answer"),
    [
        ("/unconfigured", (503, "MAIL_NOT_CONFIGURED")),
        ("/broken", (500, "INTERNAL_ERROR")),
        ("/refused", (400, "VALIDATION_ERROR")),
    ],
)
def test_an_answer_that_is_not_the_store_does_not_open_the_breaker(path, answer) -> None:
    """The breaker judges an answer by its code. Judged by status, five such answers of one
    caller, or of a host without mail, closed the route for everyone."""
    client = TestClient(_build_answering_app(_config()))

    for _ in range(5):
        responded = client.get(path)
        assert (responded.status_code, responded.json()["error"]["code"]) == answer

    sixth = client.get(path)
    assert (sixth.status_code, sixth.json()["error"]["code"]) == answer
    assert sixth.json()["error"].get("details", {}).get("reason") != "circuit_open"


def test_five_bodies_the_parser_cannot_take_do_not_close_sign_in(monkeypatch) -> None:
    """Deep JSON is valid and within the body limit, only nested past what the parser takes: the
    route answered 500 five times, and the breaker closed sign-in for the next caller."""
    from agents_memory.platform import app as app_module
    from agents_memory.platform import app_routes_auth

    session = {
        "access_token": "ams_" + "t" * 20,  # a throwaway
        "token_type": "bearer",
        "expires_at": "2030-01-01T00:00:00Z",
        "user_id": "u_test",
        "email": "nobody@example.invalid",
    }

    class Store:  # the sign-in route's connection: a stand-in, so an ordinary sign-in succeeds
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def commit(self):
            pass

    monkeypatch.setattr(app_routes_auth, "_no_context", Store)
    monkeypatch.setattr(accounts, "login", lambda conn, email, password: session)
    client = TestClient(app_module.create_app())
    deep = b"[" * 100_000 + b"]" * 100_000

    refused = [
        client.post(
            "/am/v1/auth/session",
            content=deep,
            headers={"Content-Type": "application/json"},
        )
        for _ in range(5)
    ]
    assert [(r.status_code, r.json()["error"]["code"]) for r in refused] == [
        (400, "VALIDATION_ERROR")
    ] * 5
    assert refused[0].json()["error"]["details"] == {
        "fields": [{"field": "body", "reason": "json_invalid"}]
    }

    ordinary = client.post(
        "/am/v1/auth/session", json={"email": session["email"], "password": "throwaway-pass-123"}
    )
    assert ordinary.status_code == 200 and ordinary.json() == session


def test_an_unconfigured_mail_host_answers_every_link_request(monkeypatch) -> None:
    """Without mail the link routes answer ``503 MAIL_NOT_CONFIGURED`` to every email. That is
    the host's state, not a store that died: judged by status, the sixth request on was
    ``circuit_open``, which says the store is dead."""
    from agents_memory.platform import app as app_module

    monkeypatch.setattr(mail, "mail_configured", lambda: False)
    client = TestClient(app_module.create_app())
    body = {"email": "nobody@example.invalid"}

    answers = [client.post("/am/v1/auth/magic-link", json=body) for _ in range(10)]

    assert [(r.status_code, r.json()["error"]["code"]) for r in answers] == [
        (503, "MAIL_NOT_CONFIGURED")
    ] * 10
    assert all(r.json()["error"].get("details", {}) == {} for r in answers)


def test_a_dead_store_behind_the_tools_rpc_opens_its_breaker() -> None:
    """A tool that fails on the store returns its envelope as its result, and the tools RPC
    renders it itself, outside the error handlers. That answer counts too."""

    class DeadStore:
        async def call_tool(self, name, args):
            return MemoryError(code=MemoryErrorCode.STORE_UNAVAILABLE).to_envelope()

        async def list_tools(self):
            return []

    def require_identity():  # the transport's own dependency, as a stand-in that needs no store
        return None

    app = FastAPI()
    add_error_handlers(app)
    app.include_router(create_tools_router(require_identity, lambda: DeadStore()), prefix="/am/v1")
    rl.add_rate_limiting(app, _config())
    client = TestClient(app)

    answers = [client.post("/am/v1/tools/recall_memory", json={}) for _ in range(5)]
    assert [(r.status_code, r.json()["error"]["code"]) for r in answers] == [DEAD_STORE] * 5

    refused = client.post("/am/v1/tools/recall_memory", json={})
    assert (refused.status_code, refused.json()["error"]["code"]) == DEAD_STORE
    assert refused.json()["error"]["details"]["reason"] == "circuit_open"
    assert refused.json()["error"]["details"]["name"] == "route:/am/v1/tools/{mcp}"


def test_the_mcp_mount_without_a_store_opens_its_breaker() -> None:
    """The MCP mount renders its own dead-store answer; it counts like the handlers' do. The
    mount's exact path is a 307 to the slash form on every call, and a client that follows it
    makes both on one breaker. Counted as a success, the 307 stepped the failure count back
    after every refusal, so for such a client a dead store never opened the breaker."""
    from agents_memory.platform import app as app_module

    client = TestClient(app_module.create_app())  # no lifespan entered: the mount has no store
    exact = client.post("/am/v1/mcp", json={}, headers=BEARER, follow_redirects=False)
    assert exact.status_code == 307  # the shape: the exact path only redirects

    answers = [client.post("/am/v1/mcp", json={}, headers=BEARER) for _ in range(5)]
    assert [(r.status_code, r.json()["error"]["code"]) for r in answers] == [DEAD_STORE] * 5

    refused = client.post("/am/v1/mcp", json={}, headers=BEARER)
    assert refused.json()["error"]["details"]["reason"] == "circuit_open"


async def test_a_redirect_is_neither_a_success_nor_a_failure() -> None:
    """A redirect says nothing about its route. Counted as a success it stepped the failure count
    back (``on_success`` takes one off in the closed state), so a refusal and a redirect in turn
    never reached the threshold."""
    breaker = rl.CircuitBreaker(rl.CircuitBreakerConfig(failure_threshold=3))

    async def answer(status: int):
        return SimpleNamespace(status_code=status)

    def dead(answered) -> bool:
        return answered.status_code == 503

    for _ in range(2):
        await breaker.call(answer, 503, failed=dead)
        await breaker.call(answer, 307, failed=dead)

    assert breaker.get_stats()["failure_count"] == 2  # both refusals kept
    await breaker.call(answer, 503, failed=dead)
    assert breaker.get_state() is rl.CircuitState.OPEN


def test_another_answer_of_the_route_takes_one_off_the_count(monkeypatch) -> None:
    """The count the page describes, run on the wired app. The breaker counts: a dead-store answer
    adds one and another answer of the route takes one off, so four dead-store answers, a ``401``
    to a request without a bearer (the store is never asked) and two more dead-store answers
    reach the threshold: the request after them is refused."""
    from agents_memory.platform import app as app_module

    monkeypatch.setattr(app_module, "_db_engine", _dead_store)
    client = TestClient(app_module.create_app())

    first = [client.get("/am/v1/me", headers=BEARER) for _ in range(4)]
    assert [r.json()["error"]["code"] for r in first] == ["STORE_UNAVAILABLE"] * 4
    assert client.get("/am/v1/me").status_code == 401  # no bearer: the route needs no store

    more = [client.get("/am/v1/me", headers=BEARER) for _ in range(2)]
    assert [r.json()["error"]["code"] for r in more] == ["STORE_UNAVAILABLE"] * 2
    assert [r.json()["error"].get("details", {}) for r in more] == [{}, {}]  # the route's answers

    refused = client.get("/am/v1/me", headers=BEARER)
    assert refused.json()["error"]["details"]["reason"] == "circuit_open"


def test_parameterized_wired_routes_share_one_template_breaker(monkeypatch) -> None:
    """The ``/am/v1`` routes live in routers included under a prefix, which the template match
    skipped: every concrete path had a breaker of its own, so a burst spread over team ids never
    opened one, and rotating the id minted a breaker per path (REL-02)."""
    from agents_memory.platform import app as app_module

    monkeypatch.setattr(app_module, "_db_engine", _dead_store)
    client = TestClient(app_module.create_app())

    first = [client.get("/am/v1/teams/team_a/members", headers=BEARER) for _ in range(5)]
    assert [(r.status_code, r.json()["error"]["code"]) for r in first] == [DEAD_STORE] * 5

    for team in ("team_b", "team_" + "z" * 32):
        refused = client.get(f"/am/v1/teams/{team}/members", headers=BEARER)
        assert (refused.status_code, refused.json()["error"]["code"]) == DEAD_STORE
        assert refused.json()["error"]["details"]["reason"] == "circuit_open"
        assert refused.json()["error"]["details"]["name"] == "route:/am/v1/teams/{team_id}/members"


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
