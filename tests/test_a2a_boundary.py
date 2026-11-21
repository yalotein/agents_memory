"""A2A boundary proof (M4): the wedge never resolves an A2A fleet credential.

Credential shapes: personal API keys are ``sk_am_<hex>`` and team keys are also
``sk_am_``-shaped (the scope rides on the key row, §4.1 of the team design); A2A
fleet credentials are ``sk_a2a_``-shaped plaintext keys
(`extensions/testing/demo_agent/main.py`). The agents_memory wedge must fail
CLOSED on every A2A-shaped credential at both auth seams:

* MCP seam — ``extensions/memory/server.py::KeyResolver.resolve`` composes
  ``verify_key`` (the prefix gate) with the membership exchange. A
  non-``sk_am_`` key must die at the prefix gate with ``AuthError`` → the
  ``UNAUTHORIZED`` envelope — never reach the membership exchange (which would
  render the ``NOT_FOUND``-with-detail shape), and never touch the store.
* ``verify_key`` direct — the same prefix gate, with a lookup that must never
  be called for a foreign prefix.
* HTTP seam — ``require_principal``
  (``extensions/custom_services/langchain_agent/app.py``) dispatches on the
  credential shape: only ``sk_am_`` reaches the Postgres api-key plane. Any
  other Bearer — including ``sk_a2a_…`` — falls into the optional remote-GoTrue
  JWT plane, which answers 401 (GoTrue rejects) or 503 (plane unprovisioned).
  An ``sk_a2a_`` Bearer therefore never resolves a wedge identity, never gets
  200, and never sees more than the generic auth failure.

Fixture conventions follow ``tests/test_auth_app.py``.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from extensions.auth.apikey import (
    DEFAULT_PREFIX,
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    hash_key,
    verify_key,
)
from extensions.memory.errors import MemoryErrorCode
from extensions.memory.server import KeyResolver, _guard

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
jwt_verify = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.jwt_verify"
)

# Fail-closed membership for the HTTP seam: 401 (credential refused), 403
# (shared-scope refusal — unreachable for a non-sk_am_ bearer, kept in the set
# so the assertion stays shape-based, not code-based), 503 (JWT plane
# unprovisioned). The exact code depends on local Supabase provisioning; 200
# and any resolved-identity envelope are never acceptable.
FAIL_CLOSED_STATUSES = {401, 403, 503}

# A fleet-credential shape: well-formed, high-entropy, never a wedge key row.
A2A_KEY = "sk_a2a_" + "ab" * 16

# Every shape that must never resolve: the A2A prefix, foreign-provider shapes,
# a prefix near-miss, a JWT shape, an opaque token, and the empty credential.
FOREIGN_PRESENTED_KEYS = [
    A2A_KEY,
    "sk_a2a_" + "ff" * 16,
    "sk_live_" + "cd" * 16,
    "sk-am-near-miss",
    "eyJhbGciOiJIUzI1NiJ9.fleet-agent-signature",
    "tok-fleet-agent-7",
]


# --------------------------------------------------------------------------- #
# MCP seam — KeyResolver.resolve + the _guard envelope                        #
# --------------------------------------------------------------------------- #


class _NeverTouchedRepo:
    """Repo stand-in proving the prefix gate runs BEFORE any store lookup."""

    def _connect(self):  # pragma: no cover - reached only on a regression
        raise AssertionError("store must never be touched for a non-sk_am_ key")


@pytest.mark.parametrize("presented", FOREIGN_PRESENTED_KEYS)
def test_resolver_fails_closed_on_non_sk_am_key(presented):
    """resolve() on any non-sk_am_ shape → AuthError at the prefix gate, which
    the envelope layer maps to UNAUTHORIZED — never the membership exchange's
    NOT_FOUND-with-detail."""
    resolver = KeyResolver(_NeverTouchedRepo())
    with pytest.raises(AuthError) as excinfo:
        resolver.resolve(presented)
    assert excinfo.value.reason == "bad_prefix"


def test_resolver_fails_closed_on_missing_key():
    resolver = KeyResolver(_NeverTouchedRepo())
    with pytest.raises(AuthError) as excinfo:
        resolver.resolve(None)
    assert excinfo.value.reason == "missing"


@pytest.mark.parametrize("presented", FOREIGN_PRESENTED_KEYS)
def test_guard_maps_foreign_key_to_unauthorized_never_not_found(presented, monkeypatch):
    """The _guard choke point (every MCP tool) renders the closed UNAUTHORIZED
    envelope for an A2A-shaped key — the tool body never runs, and the code is
    never NOT_FOUND-with-detail."""
    resolver = KeyResolver(_NeverTouchedRepo())

    def _work(_identity):  # pragma: no cover - must never run
        raise AssertionError("tool body must never run for a foreign key")

    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", presented)  # credentials come from env, never arguments
    envelope = _guard(resolver, _work)
    error = envelope["error"]
    assert error["code"] == MemoryErrorCode.UNAUTHORIZED.value
    assert error["code"] != MemoryErrorCode.NOT_FOUND.value
    assert error["details"]["reason"] == "bad_prefix"
    # Closed envelope: the presented credential is never echoed.
    assert presented not in str(envelope)


def test_guard_maps_missing_key_to_unauthorized(monkeypatch):
    monkeypatch.delenv("AGENTS_MEMORY_API_KEY", raising=False)
    monkeypatch.delenv("AGENTS_MEMORY_KEY_ALIAS", raising=False)
    resolver = KeyResolver(_NeverTouchedRepo())
    envelope = _guard(resolver, lambda _identity: {"ran": True})
    assert envelope["error"]["code"] == MemoryErrorCode.UNAUTHORIZED.value
    assert envelope["error"]["details"]["reason"] == "missing"


# --------------------------------------------------------------------------- #
# verify_key direct — the prefix gate                                         #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("presented", FOREIGN_PRESENTED_KEYS)
def test_verify_key_rejects_foreign_prefix_before_lookup(presented):
    """verify_key raises bad_prefix WITHOUT calling the lookup: an A2A-shaped
    credential can never even probe the api_keys store."""
    called = False

    def _lookup(_key_hash):  # pragma: no cover - must never run
        nonlocal called
        called = True
        raise AssertionError("lookup must never run for a foreign prefix")

    with pytest.raises(AuthError) as excinfo:
        verify_key(presented, _lookup)
    assert excinfo.value.reason == "bad_prefix"
    assert called is False


def test_verify_key_sk_am_shape_still_resolves():
    """Positive control against a vacuous proof: the prefix gate passes a real
    sk_am_ shape and the pluggable dict lookup resolves it (same seam pattern
    as tests/test_principal.py::test_verify_key_then_principal_is_the_composed_server_path)."""
    plaintext = DEFAULT_PREFIX + "positive-control-material"
    record = KeyRecord(
        key_hash=hash_key(plaintext),
        identity=Identity(tenant="user-1", user="user-1"),
        status=KeyStatus.ACTIVE,
    )
    lookup = lambda h: record if h == record.key_hash else None

    identity = verify_key(plaintext, lookup)
    assert identity == Identity(tenant="user-1", user="user-1")


# --------------------------------------------------------------------------- #
# HTTP seam — require_principal dispatches on the credential shape            #
# --------------------------------------------------------------------------- #


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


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


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    """Supabase-configured app (conventions from tests/test_auth_app.py): the
    fake GoTrue resolves only ``tok-<sub>`` bearers and rejects everything
    else — so an sk_a2a_ credential must fall into the JWT plane and be
    refused there."""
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


@pytest.fixture()
def no_supabase_client(monkeypatch) -> TestClient:
    """Postgres-native mode: no Supabase env → the JWT plane is unprovisioned
    and declines cleanly (503), per tests/test_auth_app.py::pg_client."""
    for var in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_JWT_AUD",
        "SUPABASE_SERVICE_ROLE_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(app_module, "_memory_repo", _fake_repo_factory())
    return TestClient(app_module.create_app())


def _assert_never_resolves(resp, presented: str) -> None:
    """The shared HTTP assertion: fail-closed status, generic auth envelope,
    no resolved wedge identity, no echo of the presented credential."""
    assert resp.status_code != 200
    assert resp.status_code in FAIL_CLOSED_STATUSES
    body = resp.json()
    # Generic auth-failure envelope only — a resolved identity would carry
    # tenant_id/sub/principal_id (see test_auth_app.py::test_agent_with_valid_bearer).
    assert set(body) == {"error"}
    for identity_field in ("tenant_id", "sub", "principal_id", "provisioned", "email"):
        assert identity_field not in body
    # The presented credential never appears in the response.
    assert presented not in resp.text


@pytest.mark.parametrize(
    "presented",
    [
        A2A_KEY,
        "sk_live_" + "cd" * 16,
        "sk-am-near-miss",
    ],
)
def test_agent_never_accepts_a_non_sk_am_bearer(client, presented):
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {presented}"},
        json={"message": "hello from the fleet", "session_id": "s-1"},
    )
    _assert_never_resolves(resp, presented)


@pytest.mark.parametrize("presented", [A2A_KEY, "sk_live_" + "cd" * 16])
def test_tenant_never_accepts_a_non_sk_am_bearer(client, presented):
    resp = client.get("/tenant", headers={"Authorization": f"Bearer {presented}"})
    _assert_never_resolves(resp, presented)


def test_agent_with_a2a_bearer_fails_closed_without_supabase(no_supabase_client):
    """No Supabase provisioning → the JWT plane the A2A bearer falls into
    answers a clean 503: still never 200, still no resolved identity."""
    resp = no_supabase_client.post(
        "/agent",
        headers={"Authorization": f"Bearer {A2A_KEY}"},
        json={"message": "hello from the fleet", "session_id": "s-1"},
    )
    _assert_never_resolves(resp, A2A_KEY)


def test_tenant_with_a2a_bearer_fails_closed_without_supabase(no_supabase_client):
    resp = no_supabase_client.get(
        "/tenant", headers={"Authorization": f"Bearer {A2A_KEY}"}
    )
    _assert_never_resolves(resp, A2A_KEY)
