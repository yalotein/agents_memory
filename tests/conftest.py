"""Gateway fixtures: one recording MockTransport serves platform.test and ragflow.test.

Sessions live in the real QA Postgres (``PgSessionStore``), so every fixture that
builds a gateway with a store skips without ``AGENTS_MEMORY_TEST_QA_DSN``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from contextlib import contextmanager
from types import SimpleNamespace

import _repo_test_support as _support
import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from agents_memory.memory._dsn import APP_DSN_ENV
from agents_memory.memory.db import create_engine
from agents_memory.memory.ragflow_tenants import tenant_email
from agents_memory.memory.token_vault import TokenVault
from agents_memory.platform.gateway import app as gateway_app
from agents_memory.platform.gateway.sessions import PgSessionStore

ACCOUNT_ID = "u_a"
CHAT_MARKER = f"[agents-memory-owner:{hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:24]}]"
SEARCH_MARKER = (
    f"[agents-memory-search-owner:{hashlib.sha256(ACCOUNT_ID.encode()).hexdigest()[:24]}]"
)
OWNED_SEARCH = {
    "id": "s-a",
    "description": f"{SEARCH_MARKER}\nmine",
    "search_config": {"kb_ids": ["ds-a"]},
}
OWNED_CHAT = {
    "id": "chat-a",
    "name": "c",
    "description": f"{CHAT_MARKER}\nmine",
    "dataset_ids": ["ds-a"],
}
VAULT = TokenVault({"k1": b"k" * 32}, "k1")
KEYS = "k1:" + base64.b64encode(b"k" * 32).decode()
_UPSERT = sa.text(
    "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed, status)"
    " VALUES (:s, :e, :t, :st) ON CONFLICT (scope_id) DO UPDATE SET"
    " token_sealed = EXCLUDED.token_sealed, status = EXCLUDED.status"
)


class _Body(httpx.AsyncByteStream):
    # A real async stream: the gateway forwards with aiter_raw(), which a pre-read body refuses.
    def __init__(self, data: bytes):
        self.data = data

    async def __aiter__(self):
        yield self.data


def _json(payload) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "application/json"},
        stream=_Body(json.dumps(payload).encode()),
    )


@pytest.fixture(scope="session")
def qa_engine():
    if (
        _support._APP_URL is None or _support._OWNER_URL is None
    ):  # the reason text marks this as a DB-gated skip
        pytest.skip("requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)")
    # The owner: the platform directory is faked, so its fake workspaces have no membership rows for the
    # gateway's checked RLS context; the member check itself is test_rls_platform.py.
    engine = create_engine(_support._OWNER_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def fake_upstream(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html><head></head><body>application shell</body></html>")
    (tmp_path / "conf.json").write_text('{"appName":"RAGFlow"}')
    monkeypatch.setenv("AM_RAGFLOW_WEB_DIST", str(tmp_path))
    monkeypatch.setenv("AM_PLATFORM_URL", "http://platform.test")
    monkeypatch.setenv("RAGFLOW_BASE_URL", "http://ragflow.test")
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)  # the gateway never reads it (P10-12)
    monkeypatch.setenv("AM_RAGFLOW_TOKEN_KEYS", KEYS)
    directory = [
        {"workspace_id": ACCOUNT_ID, "name": "Personal", "kind": "personal", "dataset_id": None},
        {"workspace_id": "team_a", "name": "Team A", "kind": "team", "dataset_id": "ds-a"},
    ]
    platform_calls: list[httpx.Request] = []
    overrides: dict = {}  # path -> handler(request), platform or RAGFlow; set through ``g.on(path, fn)``
    ragflow_calls: list[httpx.Request] = []
    searches: dict[str, dict] = {}

    def platform(request: httpx.Request) -> httpx.Response:
        platform_calls.append(request)
        if request.url.path in overrides:
            return overrides[request.url.path](request)
        route = (request.method, request.url.path)
        if route == ("GET", "/am/v1/me"):
            bearer = request.headers.get("authorization", "").partition(" ")[2]
            return _json(
                {
                    "user_id": ACCOUNT_ID,
                    "email": "a@example.test",
                    "auth_method": "session" if bearer.startswith("ams_") else "key",
                    "key_kind": None if bearer.startswith("ams_") else "personal",
                    "pinned_workspace_id": "team_a" if bearer == "sk_am_pinned" else None,
                }
            )
        if route == ("GET", "/am/v1/workspaces"):
            return _json({"workspaces": directory})
        if request.method == "GET" and re.fullmatch(
            r"/am/v1/workspaces/[^/]+/datasets", request.url.path
        ):
            ws = request.url.path.split("/")[
                4
            ]  # the default dataset only, as the directory binds it
            bound = [
                w["dataset_id"] for w in directory if w["workspace_id"] == ws and w["dataset_id"]
            ]
            return _json(
                {
                    "workspace_id": ws,
                    "datasets": [
                        {"dataset_id": d, "name": None, "is_default": True} for d in bound
                    ],
                }
            )
        if route == ("POST", "/am/v1/tools/list_documents"):
            return _json(
                {"workspace_id": json.loads(request.content)["workspace_id"], "dataset_id": "ds-a"}
            )
        if route == ("DELETE", "/am/v1/auth/session"):
            return httpx.Response(204)
        return _json({})

    def ragflow(request: httpx.Request) -> httpx.Response:
        ragflow_calls.append(request)
        if request.url.path in overrides:
            return overrides[request.url.path](request)
        route = (request.method, request.url.path)
        if route == ("GET", "/api/v1/datasets/ds-a/documents"):
            docs = [{"id": "doc-a", "thumbnail": "/api/v1/documents/images/img-a"}]
            return _json({"code": 0, "data": {"docs": docs, "total": 1}})
        if route == ("GET", "/api/v1/chats"):
            return _json({"code": 0, "data": {"chats": [dict(OWNED_CHAT)], "total": 1}})
        if route == ("GET", "/api/v1/chats/chat-a"):
            return _json({"code": 0, "data": dict(OWNED_CHAT)})
        if (
            request.method == "GET"
            and request.url.path.removeprefix("/api/v1/searches/") in searches
        ):
            return _json(
                {
                    "code": 0,
                    "data": dict(searches[request.url.path.removeprefix("/api/v1/searches/")]),
                }
            )
        return _json({"code": 0, "data": {}})

    def upstream(request: httpx.Request) -> httpx.Response:
        return platform(request) if request.url.host == "platform.test" else ragflow(request)

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway_app.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs),
    )
    return SimpleNamespace(
        platform_calls=platform_calls,
        ragflow_calls=ragflow_calls,
        directory=directory,
        searches=searches,
        overrides=overrides,
    )


PERSONAL_KEY = "sk_am_a"


def _put_session(client: TestClient, bearer: str = PERSONAL_KEY, body: dict | None = None):
    return client.put(
        "/workbench/session",
        json={} if body is None else body,
        headers={"Authorization": f"Bearer {bearer}", "Origin": "http://testserver"},
    )


@pytest.fixture
def make_gateway(fake_upstream, qa_engine):
    """``with make_gateway() as g``: one gateway process; a second one models a restart.

    ``g.on(path, fn)`` answers platform or RAGFlow ``path`` with ``fn(g, request)``.
    """

    @contextmanager
    def build():
        store = PgSessionStore(qa_engine)
        with TestClient(gateway_app.create_app(session_store=store)) as client:
            g = SimpleNamespace(
                **vars(fake_upstream),
                client=client,
                store=store,
                state=client.app.state,
                run=lambda coro: client.portal.call(lambda: coro),
                put_session=lambda bearer=PERSONAL_KEY, body=None: _put_session(
                    client, bearer, body
                ),
                enter=lambda workspace_id="team_a": _put_session(
                    client, body={"workspace_id": workspace_id}
                ),
                bearer=PERSONAL_KEY,
                entry_response=None,
                cookie_value=None,
            )
            g.on = lambda path, fn: fake_upstream.overrides.__setitem__(
                path, lambda request: fn(g, request)
            )
            yield g

    return build


@pytest.fixture
def gateway(make_gateway):
    with make_gateway() as built:
        yield built


@pytest.fixture
def gateway_without_store(fake_upstream, monkeypatch):
    monkeypatch.delenv(APP_DSN_ENV, raising=False)
    with TestClient(gateway_app.create_app()) as client:
        yield client


@pytest.fixture
def tenant_rows(qa_engine):  # qa_engine: skips without a QA DSN
    """``seed(scope, status, token)`` upserts a ``ragflow_tenants`` row as the owner (row-level
    security); rows are parked after the test."""
    seeded: list[str] = []
    owner = create_engine(_support._OWNER_URL)

    def seed(scope: str, status: str, token: str | None = None) -> None:
        seeded.append(scope)
        with owner.begin() as conn:
            conn.execute(
                _UPSERT,
                {
                    "s": scope,
                    "e": tenant_email(scope, b"gateway-test"),
                    "st": status,
                    "t": VAULT.seal(scope, token) if token else None,
                },
            )

    yield seed
    with owner.begin() as conn:  # park the rows (`pending`, no token), as before
        conn.execute(
            sa.text(
                "UPDATE agents_memory.ragflow_tenants SET status = 'pending', token_sealed = NULL"
                " WHERE scope_id = ANY(:s)"
            ),
            {"s": seeded},
        )
    owner.dispose()


@pytest.fixture
def entered(gateway, tenant_rows):
    """Team A entered; its tenant is ``active`` with token ``tok-a``."""
    tenant_rows("team_a", "active", "tok-a")
    response = gateway.enter("team_a")
    assert response.status_code == 200, response.text
    gateway.entry_response = response
    gateway.cookie_value = gateway.client.cookies.get("am_workspace_session")
    return gateway


@pytest.fixture
def entered_by_session(gateway):
    """Signed in with a native session token: personal workspace, no dataset preparation."""
    gateway.bearer = "ams_session_a"
    gateway.response = gateway.put_session(bearer=gateway.bearer)
    assert gateway.response.status_code == 200, gateway.response.text
    return gateway


@pytest.fixture
def entered_with_owned_search(entered):
    entered.searches["s-a"] = OWNED_SEARCH
    return entered
