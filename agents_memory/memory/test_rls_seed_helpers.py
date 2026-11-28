"""P12-6: the shared seed helpers write as the owner, so they work under ``conn`` and ``rls_conn``."""

from __future__ import annotations

import uuid

import _repo_test_support as _repo_support
import _retention_test_support as _retention_support
import _server_test_support as _server_support
import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db

from agents_memory.memory import rls
from agents_memory.memory.repo import Scope

pytestmark = requires_db


def _count(c: sa.Connection, sql: str, **params) -> int:
    return c.execute(sa.text(sql), params).scalar()


def test_server_seed_helpers_work_under_rls(rls_conn):
    team = f"team_{uuid.uuid4().hex}"
    _server_support._seed_team(rls_conn, team)
    _server_support._seed_membership(rls_conn, team, "u_o", role="owner")
    key = _server_support._seed_team_key(rls_conn, team, "u_o")
    with rls.context(rls_conn, tenant=team, user="u_o"):
        assert (
            _count(rls_conn, "SELECT count(*) FROM agents_memory.api_keys WHERE tenant=:t", t=team)
            == 1
        )
    assert key.startswith("sk_am_")
    _server_support._remove_membership(rls_conn, team, "u_o")
    with as_owner(rls_conn):
        assert (
            _count(
                rls_conn, "SELECT count(*) FROM agents_memory.memberships WHERE tenant=:t", t=team
            )
            == 0
        )


def test_repo_seed_helpers_work_under_rls(rls_conn):
    u = f"u_{uuid.uuid4().hex[:8]}"
    scope = Scope(tenant=u, user_id=u, namespace="default", thread_id="th")
    _repo_support._insert_memory_at(rls_conn, scope, content="x", created_at=_repo_support._T1)
    _repo_support._insert_finding_at(
        rls_conn, scope, summary="f", status="confirmed", created_at=_repo_support._T1
    )
    team = _repo_support._seed_team(rls_conn, {u: "owner"})
    with rls.context(rls_conn, tenant=u, user=u):
        assert (
            _count(rls_conn, "SELECT count(*) FROM agents_memory.memories WHERE tenant=:t", t=u)
            == 1
        )
        assert (
            _count(rls_conn, "SELECT count(*) FROM agents_memory.findings WHERE tenant=:t", t=u)
            == 1
        )
    with rls.context(rls_conn, tenant=team, user=u):
        assert (
            _count(
                rls_conn, "SELECT count(*) FROM agents_memory.memberships WHERE tenant=:t", t=team
            )
            == 1
        )


def test_retention_seed_helpers_work_under_rls(rls_conn):
    team = _retention_support._team_id()
    _retention_support._seed_team(rls_conn, team=team, owner="u_o")
    _retention_support._seed_policy(rls_conn, team=team, days=30)
    _retention_support._seed_memory(rls_conn, tenant=team, user_id="u_o", content="c")
    with rls.context(rls_conn, tenant=team, user="u_o"):
        assert (
            _count(
                rls_conn,
                "SELECT retention_days FROM agents_memory.team_policies WHERE tenant=:t",
                t=team,
            )
            == 30
        )
        assert (
            _count(rls_conn, "SELECT count(*) FROM agents_memory.memories WHERE tenant=:t", t=team)
            == 1
        )


def test_as_owner_restores_app_role(rls_conn):
    with as_owner(rls_conn):
        assert rls_conn.execute(sa.text("SELECT current_user")).scalar() == "am_migrate"
    assert rls_conn.execute(sa.text("SELECT current_user")).scalar() == "am_app"


def test_as_owner_keeps_an_owner_connection_the_owner(owner_engine):
    with owner_engine.connect() as c, c.begin():
        with as_owner(c):
            pass
        assert c.execute(sa.text("SELECT current_user")).scalar() == "am_migrate"
