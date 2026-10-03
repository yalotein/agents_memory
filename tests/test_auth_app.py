"""In-process tests for the orchestrator app factory (``app.create_app``).

Drives the real FastAPI app through ``TestClient`` (no live network, no running
server). Covers:

* ``GET /health`` → 200 liveness.
* ``GET /tenant`` — 200 with ``tenant_id == sub`` for a valid Bearer token;
  401 for a missing or invalid Bearer.
* ``POST /agent`` — 200 ``status="accepted"`` running the real M6 orchestrator
  step (recall → deterministic response → persist) over a fake repo seam for a
  valid Bearer; 401 for a missing Bearer; 400 for a missing session scope
  (fail-closed per M4).
* ``POST /login`` — returns the projected session payload with the GoTrue HTTP
  seam monkeypatched; an upstream auth failure renders a clean JSON error.
* the hardening middleware actually wired by ``create_app``.
* lifespan disposal (REL-05) — leaving the ``TestClient`` context (app
  shutdown) disposes the lazy engine/repo singletons and clears their caches.

Auth is verified REMOTELY against GoTrue's ``/auth/v1/user`` — the app holds only
``SUPABASE_URL`` + ``SUPABASE_ANON_KEY``. Tests monkeypatch the ``jwt_verify._get``
seam: a bearer token of the form ``tok-<sub>`` resolves to user ``<sub>``; any
other token is rejected (401), standing in for a token GoTrue refuses.
"""

from __future__ import annotations

import importlib
import uuid as _uuid
from unittest.mock import Mock

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from extensions.auth.apikey import generate_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
gotrue = importlib.import_module("extensions.custom_services.langchain_agent.auth.gotrue")
jwt_verify = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.jwt_verify"
)

# The sk_am_ auth tests exercise the REAL Postgres api_keys store (minted rows
# are deleted in fixture teardown). Skip cleanly when no DSN is configured.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _mint(*, sub: str = "user-123") -> str:
    """An opaque bearer token the mocked GoTrue resolves to ``sub``."""
    return f"tok-{sub}"


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    """A TestClient over a freshly built app wired for URL+anon remote verify.

    ``jwt_verify._get`` is stubbed so a ``Bearer tok-<sub>`` resolves to user
    ``<sub>`` (audience ``authenticated``) and any other token is a 401. No
    service-role config → ``provisioning`` resolves ``provisioned=False``.
    """
    monkeypatch.setenv("SUPABASE_URL", "https://supa.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    def fake_get(url, *, headers):
        token = headers.get("Authorization", "").partition(" ")[2]
        if token.startswith("tok-"):
            sub = token[len("tok-"):]
            return _FakeResponse(
                200,
                {
                    "id": sub,
                    "aud": "authenticated",
                    "role": "authenticated",
                    "email": "user@example.com",
                },
            )
        return _FakeResponse(401, {"msg": "invalid token"})

    monkeypatch.setattr(jwt_verify, "_get", fake_get)
    monkeypatch.setattr(app_module, "_memory_repo", _fake_repo_factory())
    return TestClient(app_module.create_app())


class _FakeRepo:
    """Minimal in-memory stand-in for the MemoryRepo seam behind /agent."""

    def __init__(self) -> None:
        self.memories: list[dict] = []

    def recall_memories(self, scope, *, query=None, kind=None, limit=10):
        return [
            {"memory_id": m["memory_id"], "kind": m["kind"], "content": m["content"]}
            for m in self.memories
        ][:limit]

    def record_memory(self, scope, content, *, kind="note", tags=None, **kw):
        memory = {
            "memory_id": f"mem-{len(self.memories) + 1}",
            "kind": kind,
            "content": content,
        }
        self.memories.append(memory)
        return memory


def _fake_repo_factory():
    """Return a factory returning ONE shared fake repo per test (stateful)."""
    shared = _FakeRepo()
    return lambda: shared


# --------------------------------------------------------------------------- #
# health                                                                      #
# --------------------------------------------------------------------------- #


def test_health_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == app_module.SERVICE_NAME


# --------------------------------------------------------------------------- #
# /tenant — auth gating                                                       #
# --------------------------------------------------------------------------- #


def test_tenant_with_valid_bearer(client):
    token = _mint(sub="alice")
    resp = client.get("/tenant", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["sub"] == "alice"
    assert body["tenant_id"] == "alice"
    assert body["email"] == "user@example.com"
    # URL+anon path: no service-role write → provisioned is always False.
    assert body["provisioned"] is False


def test_tenant_without_bearer_is_401(client):
    resp = client.get("/tenant")
    assert resp.status_code == 401


def test_tenant_with_invalid_bearer_is_401(client):
    resp = client.get("/tenant", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


def test_tenant_with_token_gotrue_rejects_is_401(client):
    # A token GoTrue refuses (e.g. forged/expired/revoked) → upstream non-200 → 401.
    resp = client.get("/tenant", headers={"Authorization": "Bearer forged-xyz"})
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# /agent — auth gating + the real M6 orchestrator step (over a fake repo seam) #
# --------------------------------------------------------------------------- #


def test_agent_with_valid_bearer(client):
    token = _mint(sub="bob")
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "hello", "session_id": "s-1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "accepted"
    assert body["tenant_id"] == "bob"
    assert body["sub"] == "bob"
    assert body["principal_id"] == "bob"
    assert body["session_id"] == "s-1"
    assert body["thread_id"] == "s-1"
    # The deterministic step echoes the message and persists the interaction.
    assert "hello" in body["response"]
    assert body["recalled"] == []
    assert body["recorded_memory_id"]


def test_agent_second_request_recalls_first(client):
    token = _mint(sub="bob")
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post(
        "/agent", headers=headers, json={"message": "I prefer Vim", "session_id": "s-1"}
    )
    assert first.status_code == 200
    second = client.post(
        "/agent", headers=headers, json={"message": "what editor?", "session_id": "s-1"}
    )
    assert second.status_code == 200
    # The first interaction was persisted and is recalled into the second response.
    assert "I prefer Vim" in second.json()["response"]
    assert any("Vim" in m["content"] for m in second.json()["recalled"])


def test_agent_without_bearer_is_401(client):
    resp = client.post("/agent", json={"message": "hello"})
    assert resp.status_code == 401


def test_agent_missing_session_id_is_fail_closed(client):
    """No scope, no agent run: M4 resolve_thread_id fails closed → 400."""
    token = _mint(sub="carol")
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "no session"},
    )
    assert resp.status_code == 400
    assert "thread_id" in resp.json()["detail"]


# --------------------------------------------------------------------------- #
# /login — GoTrue brokering (HTTP seam monkeypatched)                         #
# --------------------------------------------------------------------------- #


def test_login_returns_session(client, monkeypatch):
    captured = {}

    def fake_post(url, *, headers, json):
        captured["url"] = url
        captured["json"] = json
        return _FakeResponse(
            200,
            {
                "access_token": "at-123",
                "refresh_token": "rt-456",
                "token_type": "bearer",
                "expires_in": 3600,
                "user": {"id": "user-123", "email": "user@example.com"},
            },
        )

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/login", json={"email": "user@example.com", "password": "hunter2"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "at-123"
    assert body["refresh_token"] == "rt-456"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert body["user"]["id"] == "user-123"
    # The route really brokered the password grant to GoTrue.
    assert captured["url"].endswith("/auth/v1/token?grant_type=password")
    assert captured["json"] == {"email": "user@example.com", "password": "hunter2"}


def test_login_bad_credentials_clean_401(client, monkeypatch):
    def fake_post(url, *, headers, json):
        return _FakeResponse(400, {"error_description": "Invalid login credentials"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/login", json={"email": "user@example.com", "password": "wrong"})
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["status"] == 401
    assert "Invalid login credentials" in body["error"]["message"]


def test_login_missing_field_is_422(client):
    # Pydantic request-body validation rejects a missing password.
    resp = client.post("/login", json={"email": "user@example.com"})
    assert resp.status_code == 422


# --------------------------------------------------------------------------- #
# /refresh                                                                    #
# --------------------------------------------------------------------------- #


def test_refresh_returns_session(client, monkeypatch):
    def fake_post(url, *, headers, json):
        assert url.endswith("/auth/v1/token?grant_type=refresh_token")
        assert json == {"refresh_token": "rt-456"}
        return _FakeResponse(200, {"access_token": "at-new", "refresh_token": "rt-new"})

    monkeypatch.setattr(gotrue, "_post", fake_post)

    resp = client.post("/refresh", json={"refresh_token": "rt-456"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "at-new"
    assert body["refresh_token"] == "rt-new"
    # token_type defaults to bearer when GoTrue omits it.
    assert body["token_type"] == "bearer"


# --------------------------------------------------------------------------- #
# factory / wiring                                                            #
# --------------------------------------------------------------------------- #


def test_create_app_requires_no_env(monkeypatch):
    """create_app must build with no auth/config env set."""
    for var in ("JWT_SECRET", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    app = app_module.create_app()
    assert app is not None


def test_hardening_middleware_wired(client):
    """The hardening middleware present in this checkout are actually wired."""
    wired = client.app.state.wired_hardening
    # All three hardening modules are present in this snapshot.
    assert "tracing" in wired
    assert "rate_limit" in wired
    assert "error_handlers" in wired


# --------------------------------------------------------------------------- #
# Postgres-native sk_am_ Bearer auth (A1) — real api_keys store, no Supabase  #
# --------------------------------------------------------------------------- #


def _engine() -> sa.Engine:
    return sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )


def _mint_db_key(engine: sa.Engine, tenant: str) -> str:
    """Insert an active sk_am_ key row for ``tenant``; return the plaintext."""
    plaintext, key_hash = generate_key()
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.api_keys
                    (id, key_hash, tenant, user_id, sub, status, tenant_origin)
                VALUES
                    (:id, :h, :t, :u, :s, 'active', 'provisioned')
                """
            ),
            {"id": str(_uuid.uuid4()), "h": key_hash, "t": tenant, "u": tenant, "s": tenant},
        )
    return plaintext


@pytest.fixture()
def pg_client(monkeypatch) -> TestClient:
    """TestClient in Postgres-only mode: NO Supabase env, real api_keys store.

    The JWT path is therefore unconfigured (clean 503) while the sk_am_ path
    must work against the live ``api_keys`` table — the exact deployment shape
    the user directive targets. The /agent memory seam stays faked (auth focus;
    the real-repo key path is covered in test_orchestrator_slice_e2e).
    """
    for var in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_JWT_AUD", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(app_module, "_memory_repo", _fake_repo_factory())
    return TestClient(app_module.create_app())


@requires_db
def test_agent_with_sk_am_key_works(pg_client):
    """Bearer sk_am_… → verified against Postgres → same Principal as the JWT path."""
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        resp = pg_client.post(
            "/agent",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hello over api key", "session_id": "s-1"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # Same response contract the JWT path returns.
        assert body["status"] == "accepted"
        assert body["tenant_id"] == tenant
        assert body["sub"] == tenant
        assert body["principal_id"] == tenant
        assert body["recorded_memory_id"]
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant})


@requires_db
def test_agent_with_revoked_sk_am_key_is_401(pg_client):
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE agents_memory.api_keys SET status='revoked' WHERE tenant = :t"),
            {"t": tenant},
        )
    try:
        resp = pg_client.post(
            "/agent",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hi", "session_id": "s-1"},
        )
        assert resp.status_code == 401
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant})


@requires_db
def test_agent_with_unknown_sk_am_key_is_401(pg_client):
    plaintext, _ = generate_key()  # well-formed, never inserted
    resp = pg_client.post(
        "/agent",
        headers={"Authorization": f"Bearer {plaintext}"},
        json={"message": "hi", "session_id": "s-1"},
    )
    assert resp.status_code == 401


@requires_db
def test_jwt_bearer_without_supabase_config_is_clean_503(pg_client):
    """JWT-shaped bearer + no Supabase env → clean closed error, not a crash;
    the sk_am_ path keeps working in the same process (both modes covered)."""
    resp = pg_client.get("/tenant", headers={"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.fake"})
    assert resp.status_code == 503
    # Clean closed error (JSON detail), never a traceback / connection error.
    assert "SUPABASE_URL" in resp.json()["detail"]

    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        ok = pg_client.post(
            "/agent",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": "hi", "session_id": "s-1"},
        )
        assert ok.status_code == 200
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant})


@requires_db
def test_tenant_with_sk_am_key(pg_client):
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    try:
        resp = pg_client.get("/tenant", headers={"Authorization": f"Bearer {key}"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["sub"] == tenant
        assert body["tenant_id"] == tenant
        # A provisioned API key IS the provisioned credential for its identity.
        assert body["provisioned"] is True
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant})


@requires_db
def test_keys_family_accepts_sk_am_key(pg_client):
    """/provision-key + /keys work for a key-authenticated identity (own sub only)."""
    engine = _engine()
    tenant = f"t-skam-{_uuid.uuid4().hex[:8]}"
    key = _mint_db_key(engine, tenant)
    headers = {"Authorization": f"Bearer {key}"}
    try:
        prov = pg_client.post("/provision-key", json={"label": "sibling"}, headers=headers)
        assert prov.status_code == 200, prov.text
        assert prov.json()["api_key"].startswith("sk_am_")
        assert prov.json()["tenant_id"] == tenant

        listed = pg_client.get("/keys", headers=headers)
        assert listed.status_code == 200
        labels = {k["label"] for k in listed.json()["keys"]}
        assert "sibling" in labels
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant})


@requires_db
def test_sk_am_path_dsn_unset_is_clean_500(pg_client, monkeypatch):
    """DSN down under an sk_am_ bearer → clean 500, never a crash/traceback."""
    def _boom():
        raise RuntimeError("AGENTS_MEMORY_DSN not configured")

    monkeypatch.setattr(app_module, "_db_engine", lambda: _boom())
    plaintext, _ = generate_key()
    resp = pg_client.post(
        "/agent",
        headers={"Authorization": f"Bearer {plaintext}"},
        json={"message": "hi", "session_id": "s-1"},
    )
    assert resp.status_code == 500
    assert "memory store not configured" in resp.text


# --------------------------------------------------------------------------- #
# Lifespan disposal (REL-05)
# --------------------------------------------------------------------------- #


@pytest.fixture()
def seeded_singletons(request):
    """Seed the lazy ``_db_engine`` / ``_memory_repo`` caches with spies.

    Returns ``(engine_spy, repo_spy)``; the caches are cleared in a finalizer
    whether or not the app under test disposes them (assertions read call
    counts, so a non-disposing app cannot poison later tests).
    """
    engine_spy = Mock()
    repo_spy = Mock()
    vars(app_module._db_engine)["_engine"] = engine_spy
    vars(app_module._memory_repo)["_repo"] = repo_spy

    def _clear():
        vars(app_module._db_engine).pop("_engine", None)
        vars(app_module._memory_repo).pop("_repo", None)

    request.addfinalizer(_clear)
    return engine_spy, repo_spy


def test_lifespan_shutdown_disposes_lazy_singletons(seeded_singletons) -> None:
    """Exiting the TestClient context (lifespan shutdown) must dispose the
    cached SQLAlchemy engine and memory repo, and clear both caches so a
    later app instance can rebuild them (no pool leaks across boundaries)."""
    engine_spy, repo_spy = seeded_singletons

    with TestClient(app_module.create_app()) as client:
        assert client.get("/health").status_code == 200

    repo_spy.dispose.assert_called_once_with()
    engine_spy.dispose.assert_called_once_with()
    assert vars(app_module._db_engine).get("_engine") is None
    assert vars(app_module._memory_repo).get("_repo") is None


def test_lifespan_shutdown_is_noop_when_nothing_cached(monkeypatch) -> None:
    """Shutdown with no DB touch since boot: nothing to dispose, no error."""
    monkeypatch.delattr("extensions.custom_services.langchain_agent.app._db_engine._engine", raising=False)
    monkeypatch.delattr("extensions.custom_services.langchain_agent.app._memory_repo._repo", raising=False)

    with TestClient(app_module.create_app()) as client:
        assert client.get("/health").status_code == 200

    assert vars(app_module._db_engine).get("_engine") is None
    assert vars(app_module._memory_repo).get("_repo") is None
