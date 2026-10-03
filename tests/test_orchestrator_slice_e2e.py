"""M6 e2e: ``POST /agent`` persists and recalls memory through the orchestrator path.

End-to-end proof that the orchestrator owns memory: an authenticated chat
request persists an interaction, and a second request on the same thread
recalls it — through the real app (``create_app()`` + ``TestClient``), the M4
principal seam, and the real :class:`~extensions.memory.repo.MemoryRepo` /
Postgres store. No mocks on the memory path; auth is the real app seam with
the remote GoTrue verify monkeypatched (same technique as
``extensions/custom_services/langchain_agent/test_provision_key.py``).

Runs FOR REAL when ``AGENTS_MEMORY_DSN`` is set (the CI ``memory-gates`` job's
provisioned Postgres; locally, point it at a throwaway database — never the
live store). Without a DSN it self-skips with a clear reason.
"""

from __future__ import annotations

import importlib
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from extensions.custom_services.langchain_agent.auth.jwt_verify import AuthError
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

pytestmark = pytest.mark.e2e

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason=(
        f"{APP_DSN_ENV} not configured (env or secrets.env); set it to run the "
        "orchestrator slice e2e against a real Postgres"
    ),
)

app_module = importlib.import_module("extensions.custom_services.langchain_agent.app")
jwt_verify = importlib.import_module(
    "extensions.custom_services.langchain_agent.auth.jwt_verify"
)

SUB = "sub-m6-orchestrator-e2e"
ACCESS_TOKEN = "m6-e2e-valid-token"


def _claims(token: str) -> dict[str, Any]:
    if token != ACCESS_TOKEN:
        raise AuthError("invalid token")
    return {"sub": SUB, "email": "m6@example.com", "aud": "authenticated", "role": "authenticated"}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Real app; GoTrue verify stubbed; the memory repo is the REAL store."""
    monkeypatch.setattr(jwt_verify, "verify_token", lambda token: _claims(token))
    # Drop any cached repo so this client binds to the current DSN.
    monkeypatch.delattr(
        "extensions.custom_services.langchain_agent.app._memory_repo._repo",
        raising=False,
    )
    return TestClient(app_module.create_app())


@requires_db
def test_agent_persists_then_recalls_memory(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    thread_id = str(uuid.uuid4())
    marker = f"editor-preference-Vim-{uuid.uuid4().hex[:8]}"

    # 1. Persist: this interaction must land in the memory store.
    first = client.post(
        "/agent",
        headers=headers,
        json={"message": f"My favorite editor is {marker}", "session_id": thread_id},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["principal_id"] == SUB
    assert first_body["thread_id"] == thread_id
    assert first_body["recorded_memory_id"]
    assert first_body["recalled"] == []

    # 2. Recall: the second request on the SAME thread must surface the marker.
    second = client.post(
        "/agent",
        headers=headers,
        json={"message": "What editor do I prefer?", "session_id": thread_id},
    )
    assert second.status_code == 200
    second_body = second.json()
    assert marker in second_body["response"]
    assert any(marker in m["content"] for m in second_body["recalled"])


@requires_db
def test_agent_recall_is_scoped_to_thread(client: TestClient) -> None:
    """A different thread must NOT see this thread's memory (scope isolation)."""
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    marker = f"thread-secret-{uuid.uuid4().hex[:8]}"

    first = client.post(
        "/agent",
        headers=headers,
        json={"message": f"remember {marker}", "session_id": str(uuid.uuid4())},
    )
    assert first.status_code == 200

    other = client.post(
        "/agent",
        headers=headers,
        json={"message": "what do you remember?", "session_id": str(uuid.uuid4())},
    )
    assert other.status_code == 200
    assert marker not in other.json()["response"]


@requires_db
def test_agent_requires_auth_even_with_dsn(client: TestClient) -> None:
    resp = client.post("/agent", json={"message": "hi", "session_id": str(uuid.uuid4())})
    assert resp.status_code == 401


@requires_db
def test_agent_missing_scope_is_fail_closed(client: TestClient) -> None:
    resp = client.post(
        "/agent",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
        json={"message": "no scope"},
    )
    assert resp.status_code == 400


# --------------------------------------------------------------------------- #
# Postgres-native sk_am_ auth over the REAL memory store (A1)                #
# --------------------------------------------------------------------------- #

import sqlalchemy as _sa

from extensions.auth.apikey import generate_key as _generate_key


@requires_db
def test_agent_persists_then_recalls_memory_via_sk_am_key(client: TestClient) -> None:
    """Same e2e contract as the JWT test, but authenticating with a Postgres sk_am_ key."""
    engine = _sa.create_engine(
        _APP_URL, future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    tenant = f"sub-skam-e2e-{uuid.uuid4().hex[:8]}"
    plaintext, key_hash = _generate_key()
    with engine.begin() as conn:
        conn.execute(
            _sa.text(
                """
                INSERT INTO agents_memory.api_keys
                    (id, key_hash, tenant, user_id, sub, status, tenant_origin)
                VALUES (:id, :h, :t, :u, :s, 'active', 'provisioned')
                """
            ),
            {"id": str(uuid.uuid4()), "h": key_hash, "t": tenant, "u": tenant, "s": tenant},
        )
    headers = {"Authorization": f"Bearer {plaintext}"}
    thread_id = str(uuid.uuid4())
    marker = f"skam-key-marker-{uuid.uuid4().hex[:8]}"
    try:
        first = client.post(
            "/agent",
            headers=headers,
            json={"message": f"remember the marker {marker}", "session_id": thread_id},
        )
        assert first.status_code == 200
        body = first.json()
        assert body["principal_id"] == tenant
        assert body["sub"] == tenant
        assert body["recorded_memory_id"]

        second = client.post(
            "/agent",
            headers=headers,
            json={"message": "what is the marker?", "session_id": thread_id},
        )
        assert second.status_code == 200
        assert marker in second.json()["response"]
        assert any(marker in m["content"] for m in second.json()["recalled"])
    finally:
        with engine.begin() as conn:
            conn.execute(
                _sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": tenant}
            )


# --------------------------------------------------------------------------- #
# M3 /agent team semantics: a REAL team key (membership seeded, so the        #
# migration-0005 trigger approves the rows) drives /agent — a shared team    #
# step where member B recalls member A's row on the same session and both    #
# writes land in ONE event-log group. The management routes (/tenant,        #
# /provision-key) still reject team keys with 403.                            #
# --------------------------------------------------------------------------- #


@requires_db
def test_team_key_drives_agent_step_and_recalls_teammate_row(
    client: TestClient,
) -> None:
    """Two members, two real team keys: member A persists a marker on a
    session; member B's step on the SAME session_id recalls it (shared team
    scope), both rows keep their authoring sub and share ONE event group —
    while /tenant and /provision-key still answer 403 for the same key."""
    engine = _sa.create_engine(
        _APP_URL, future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    team = f"team_{uuid.uuid4().hex}"
    member_a = f"sub-teamkey-e2e-a-{uuid.uuid4().hex[:8]}"
    member_b = f"sub-teamkey-e2e-b-{uuid.uuid4().hex[:8]}"
    keys: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        conn.execute(
            _sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
                "VALUES (:t, :n, :c)"
            ),
            {"t": team, "n": "e2e", "c": member_a},
        )
        for member in (member_a, member_b):
            conn.execute(
                _sa.text(
                    "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
                    "VALUES (:t, :u, 'member', :c)"
                ),
                {"t": team, "u": member, "c": member},
            )
            plaintext, key_hash = _generate_key()
            conn.execute(
                _sa.text(
                    """
                    INSERT INTO agents_memory.api_keys
                        (id, key_hash, tenant, user_id, sub, status, tenant_origin)
                    VALUES (:id, :h, :t, :u, :s, 'active', 'team')
                    """
                ),
                {"id": str(uuid.uuid4()), "h": key_hash, "t": team, "u": member, "s": member},
            )
            keys[member] = plaintext
    thread_id = str(uuid.uuid4())
    marker = f"team-marker-{uuid.uuid4().hex[:8]}"
    try:
        # 1. Member A persists the marker on the shared team thread.
        first = client.post(
            "/agent",
            headers={"Authorization": f"Bearer {keys[member_a]}"},
            json={"message": f"remember the team marker {marker}", "session_id": thread_id},
        )
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["tenant_id"] == team
        assert first_body["sub"] == member_a
        assert first_body["principal_id"] == member_a
        first_memory_id = first_body["recorded_memory_id"]
        assert first_memory_id

        # 2. Member B, on the SAME session, recalls A's row (team-wide recall).
        second = client.post(
            "/agent",
            headers={"Authorization": f"Bearer {keys[member_b]}"},
            json={"message": "what is the team marker?", "session_id": thread_id},
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["tenant_id"] == team
        assert second_body["sub"] == member_b
        assert marker in second_body["response"]
        assert any(marker in m["content"] for m in second_body["recalled"])

        # 3. Both writes land in ONE event-log group for the team thread.
        with engine.connect() as conn:
            rows = conn.execute(
                _sa.text(
                    "SELECT investigation_id, user_id FROM agents_memory.memories "
                    "WHERE id IN (:a, :b)"
                ),
                {"a": first_memory_id, "b": second_body["recorded_memory_id"]},
            ).all()
        assert len(rows) == 2
        assert rows[0].investigation_id == rows[1].investigation_id
        assert {r.user_id for r in rows} == {member_a, member_b}

        # 4. The management routes still reject the same team key with 403.
        assert client.get("/tenant", headers={"Authorization": f"Bearer {keys[member_a]}"}).status_code == 403
        assert client.post(
            "/provision-key",
            json={},
            headers={"Authorization": f"Bearer {keys[member_a]}"},
        ).status_code == 403
    finally:
        with engine.begin() as conn:
            # FK-safe projection order (mirrors scripts/ci/smoke_live_stdio.py):
            # every projection references investigation_events(id);
            # claim_provenance also references sources(id) and claim_content(id);
            # memories references claim_content(id). Projections first, the
            # event log last.
            content_ids = [
                row[0]
                for row in conn.execute(
                    _sa.text(
                        "SELECT content_id FROM agents_memory.memories "
                        "WHERE tenant = :t AND content_id IS NOT NULL "
                        "UNION "
                        "SELECT content_id FROM agents_memory.claim_provenance "
                        "WHERE tenant = :t AND content_id IS NOT NULL"
                    ),
                    {"t": team},
                )
            ]
            for table in (
                "claim_provenance",
                "sources",
                "findings",
                "ruled_out",
                "memories",
                "investigation_events",
            ):
                conn.execute(
                    _sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                    {"t": team},
                )
            if content_ids:
                # Orphans only: never touch a claim_content row that any
                # surviving claim_provenance or memories row still references.
                conn.execute(
                    _sa.text(
                        "DELETE FROM agents_memory.claim_content c "
                        "WHERE c.id = ANY(:ids) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                        "                WHERE p.content_id = c.id) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                        "                WHERE m.content_id = c.id)"
                    ),
                    {"ids": content_ids},
                )
            conn.execute(
                _sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"), {"t": team}
            )
            conn.execute(
                _sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
            )
            # The 0006 memberships-audit trigger writes a backstop
            # membership_events row on the memberships DELETE itself, so the
            # events sweep must come AFTER it (and before the team row drops).
            conn.execute(
                _sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
                {"t": team},
            )
            # Existence-guarded: migrations 0007/0008 may not be applied on
            # every DSN these e2e tests run against.
            for table in ("team_invites", "team_policies"):
                if conn.execute(
                    _sa.text("SELECT to_regclass(:rel)"),
                    {"rel": f"agents_memory.{table}"},
                ).scalar() is not None:
                    conn.execute(
                        _sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                        {"t": team},
                    )
            conn.execute(
                _sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"), {"t": team}
            )
