"""P12-2: the checked transaction-local RLS context, repo openers and key lookups."""

from __future__ import annotations

import inspect
import uuid

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db

from agents_memory.auth.apikey import Identity, generate_key
from agents_memory.memory import rls
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.repo import MemoryRepo, Scope
from agents_memory.memory.server_auth import KeyResolver


@pytest.fixture
def app_engine_single():  # one pooled backend, so a leaked GUC would be visible
    eng = sa.create_engine(_support._APP_URL, pool_size=1, max_overflow=0)
    yield eng
    eng.dispose()


def _uid() -> str:
    return f"u_{uuid.uuid4().hex[:8]}"


@requires_db
def test_context_is_transaction_local(app_engine_single):
    with rls.connect(app_engine_single, tenant="t_a", user="t_a") as c:
        got = c.execute(sa.text("SELECT agents_memory.am_tenant(), agents_memory.am_user()")).one()
        assert tuple(got) == ("t_a", "t_a")
    with app_engine_single.connect() as c:
        assert c.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() is None


@requires_db
def test_context_cleared_after_commit(app_engine_single):
    with rls.connect(app_engine_single, tenant="t_a", user="t_a") as c:
        c.commit()
        assert c.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() is None


@requires_db
def test_context_restored_after_nested_context(rls_conn):
    with rls.context(rls_conn, tenant="t_a", user="t_a"):
        with rls.context(rls_conn, tenant="t_b", user="t_b"):
            assert rls_conn.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() == "t_b"
        assert rls_conn.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() == "t_a"
    assert rls_conn.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() is None


@requires_db
def test_context_restore_does_not_mask_errors(rls_conn):
    with (
        pytest.raises(sa.exc.ProgrammingError, match="row-level security"),
        rls.context(rls_conn, tenant="t_x", user="t_x"),
        rls_conn.begin_nested(),
    ):
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by)"
                " VALUES ('team_other', 'x', 't_x')"
            )
        )


@requires_db
def test_repo_round_trip_and_claim_content_tenant(rls_conn):
    repo = MemoryRepo.bound(rls_conn)
    u = _uid()
    s = Scope(tenant=u, user_id=u, namespace="default", thread_id="th")
    mid = repo.record_memory(s, "rls note")["memory_id"]
    assert [m["content"] for m in repo.recall_memories(s)] == ["rls note"]
    o = _uid()
    assert (
        repo.recall_memories(Scope(tenant=o, user_id=o, namespace="default", thread_id="th")) == []
    )
    with as_owner(rls_conn):
        tenant = rls_conn.execute(
            sa.text(
                "SELECT c.tenant FROM agents_memory.claim_content c"
                " JOIN agents_memory.memories m ON m.content_id = c.id WHERE m.id = :i"
            ),
            {"i": mid},
        ).scalar()
    assert tenant == u


@requires_db
def test_key_resolver_works_before_tenant_known(rls_conn):
    u = _uid()
    plaintext, key_hash = generate_key()
    with rls.context(rls_conn, tenant=u, user=u):
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)"
                " VALUES (:h, :u, :u, 'active')"
            ),
            {"h": key_hash, "u": u},
        )
    assert KeyResolver(MemoryRepo.bound(rls_conn)).resolve(plaintext) == Identity(tenant=u, user=u)


@requires_db
def test_removed_member_team_key_not_available(rls_conn):
    u, team = _uid(), f"team_{uuid.uuid4().hex}"
    plaintext, key_hash = generate_key()
    with as_owner(rls_conn):
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) VALUES (:t, 'x', :u)"
            ),
            {"t": team, "u": u},
        )
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)"
                " VALUES (:t, :u, 'owner', :u)"
            ),
            {"t": team, "u": u},
        )
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)"
                " VALUES (:h, :t, :u, 'active')"
            ),
            {"h": key_hash, "t": team, "u": u},
        )
        resolver = KeyResolver(MemoryRepo.bound(rls_conn))
    assert resolver.resolve(plaintext) == Identity(tenant=team, user=u)
    with as_owner(rls_conn):
        rls_conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
    with pytest.raises(MemoryError) as e:
        resolver.resolve(plaintext)
    assert e.value.code == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE


@requires_db
def test_set_context_maps_42501_to_not_found(rls_conn):
    with pytest.raises(MemoryError) as e:
        rls.set_context(rls_conn, tenant="team_" + uuid.uuid4().hex, user="u_x")
    assert e.value.code == MemoryErrorCode.NOT_FOUND


def test_repo_openers_require_context():
    for name in ("_begin", "_connect"):
        params = inspect.signature(getattr(MemoryRepo, name)).parameters
        assert params["tenant"].default is inspect.Parameter.empty
        assert params["user"].default is inspect.Parameter.empty
