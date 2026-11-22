"""P12-7: workspace isolation enforced by Postgres once 0019 enables row-level security.

Real login roles: ``am_app`` from the QA DSN and the owner from the migrate DSN. ``seeded_ab``
commits personal tenants A and B and team T (owner A, member C with a pinned key) through the
owner engine; its finalizer removes them. Tests that re-run migration files do it inside one
owner transaction that is rolled back.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _repo_test_support import _T1, _insert_memory_at, requires_db
from _teams_api_support import (  # noqa: F401
    World,
    v1_app,
)
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

from agents_memory.memory import keymint, rls
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.repo import MemoryRepo, Scope
from agents_memory.memory.rls import RLS_EXEMPT_TABLES

pytestmark = requires_db

MIGRATIONS = Path(__file__).parent / "migrations"
UP = MIGRATIONS / "0019_rls_enable.sql"
DOWN = MIGRATIONS / "rollback" / "0019_rls_enable.down.sql"
TENANT_COL = {
    "scope_datasets": "workspace_id",
    "ragflow_tenants": "scope_id",
    "ragflow_migration_items": "scope_id",
}
RLS_ON_SQL = (
    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " WHERE n.nspname = 'agents_memory' AND c.relrowsecurity"
)


@pytest.fixture
def app_engine(engine: sa.Engine) -> sa.Engine:
    return engine  # conftest's am_app engine


@pytest.fixture
def seeded_ab(owner_engine: sa.Engine):
    world = World(None, owner_engine)
    a, b, c = world.account("iso-a"), world.account("iso-b"), world.account("iso-c")
    team = world.team(a, name="RLS Isolation", members=(c,))
    with owner_engine.begin() as conn:
        c_key, _ = keymint.mint_key(
            conn, sub=c.user_id, tenant=team, user=c.user_id, tenant_origin="team"
        )
        for tenant in (a.user_id, b.user_id):
            _insert_memory_at(
                conn,
                Scope(tenant=tenant, user_id=tenant, namespace="default", thread_id="rls"),
                content=f"note of {tenant}",
                created_at=_T1,
            )
    yield SimpleNamespace(a=a.user_id, b=b.user_id, c=c.user_id, team=team, c_key=c_key)
    with owner_engine.begin() as conn:
        for table in ("memories", "investigation_events"):
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = ANY(:u)"),
                {"u": [a.user_id, b.user_id]},
            )
    world.cleanup()


@pytest.fixture
def platform_client(v1_app):  # noqa: F811
    return TestClient(v1_app)


@contextmanager
def _rolled_back(owner_engine: sa.Engine) -> Iterator[sa.Connection]:
    with owner_engine.connect() as conn:
        trans = conn.begin()
        try:
            yield conn
        finally:
            trans.rollback()


def _rls_tables(c: sa.Connection) -> list[str]:
    names = c.execute(
        sa.text("SELECT tablename FROM pg_tables WHERE schemaname = 'agents_memory'")
    ).scalars()
    return [t for t in names if t not in RLS_EXEMPT_TABLES]


def test_no_context_reads_nothing(app_engine, seeded_ab):
    with app_engine.connect() as c:
        tables = _rls_tables(c)
        counts = {
            t: c.execute(sa.text(f"SELECT count(*) FROM agents_memory.{t}")).scalar()
            for t in tables
        }
    assert counts == {t: 0 for t in tables}


def test_missing_where_cannot_cross_tenants(app_engine, seeded_ab):
    with rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c:
        for t in (
            "memories",
            "investigation_events",
            "claim_content",
            "prompt_templates",
            "document_annotations",
            "scope_datasets",
        ):
            col = TENANT_COL.get(t, "tenant")
            assert set(
                c.execute(sa.text(f"SELECT DISTINCT {col} FROM agents_memory.{t}")).scalars()
            ) <= {seeded_ab.a}
        assert c.execute(sa.text("SELECT count(*) FROM agents_memory.memories")).scalar() == 1


def test_cross_tenant_insert_rejected(app_engine, seeded_ab):
    with (
        rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c,
        pytest.raises(sa.exc.ProgrammingError, match="new row violates row-level security policy"),
    ):
        c.execute(
            sa.text("INSERT INTO agents_memory.claim_content (content, tenant) VALUES ('x', :b)"),
            {"b": seeded_ab.b},
        )


def test_removed_member_refused_by_the_database(
    app_engine, owner_engine, seeded_ab, platform_client
):
    with owner_engine.begin() as o:  # bypass revocation on purpose: RLS alone must refuse
        o.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :c"),
            {"t": seeded_ab.team, "c": seeded_ab.c},
        )
    with (
        pytest.raises(MemoryError) as e,
        rls.connect(app_engine, tenant=seeded_ab.team, user=seeded_ab.c),
    ):
        pass
    assert e.value.code == MemoryErrorCode.NOT_FOUND
    r = platform_client.post(
        "/am/v1/tools/recall_memory",
        json={"thread_id": "rls"},
        headers={"Authorization": f"Bearer {seeded_ab.c_key}"},
    )
    assert (
        r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
    )  # KeyResolver first


def test_forget_redacts_window_written_content(owner_engine, seeded_ab):
    a = seeded_ab.a
    scope = Scope(
        tenant=a, user_id=a, namespace="default", thread_id=f"rls-window-{uuid.uuid4().hex[:8]}"
    )
    with _rolled_back(owner_engine) as c:
        # An old build after 0018 (or behind the kill switch) wrote content without a tenant.
        cid = c.execute(
            sa.text(
                "INSERT INTO agents_memory.claim_content (content) VALUES ('window') RETURNING id"
            )
        ).scalar()
        _insert_memory_at(c, scope, content="window", created_at=_T1)
        mid = c.execute(
            sa.text(
                "UPDATE agents_memory.memories SET content_id = :cid WHERE tenant = :a AND thread_id = :th RETURNING id"
            ),
            {"cid": cid, "a": a, "th": scope.thread_id},
        ).scalar()
        c.exec_driver_sql(DOWN.read_text())
        c.exec_driver_sql(UP.read_text())
        assert (
            c.execute(
                sa.text("SELECT tenant FROM agents_memory.claim_content WHERE id = :i"), {"i": cid}
            ).scalar()
            == a
        )
        c.execute(sa.text("SET LOCAL ROLE am_app"))
        MemoryRepo.bound(c).forget_memory(scope, str(mid))
        c.execute(sa.text("RESET ROLE"))
        assert (
            c.execute(
                sa.text("SELECT redacted FROM agents_memory.claim_content WHERE id = :i"),
                {"i": cid},
            ).scalar()
            is True
        )


def test_kill_switch_round_trip(owner_engine, seeded_ab):
    with _rolled_back(owner_engine) as c:
        c.exec_driver_sql(DOWN.read_text())
        assert c.execute(sa.text(RLS_ON_SQL)).scalar() == 0
        c.execute(sa.text("SET LOCAL ROLE am_app"))
        # With RLS off am_set_context stops checking membership: B (not in T) is accepted.
        c.execute(
            sa.text("SELECT agents_memory.am_set_context(:t, :u)"),
            {"t": seeded_ab.team, "u": seeded_ab.b},
        )
        assert c.execute(sa.text("SELECT count(*) FROM agents_memory.memories")).scalar() > 0
        c.execute(sa.text("RESET ROLE"))
        c.exec_driver_sql(UP.read_text())
        assert c.execute(sa.text(RLS_ON_SQL)).scalar() > 0
        c.execute(sa.text("SET LOCAL ROLE am_app"))
        with pytest.raises(DBAPIError) as e:
            c.execute(
                sa.text("SELECT agents_memory.am_set_context(:t, :u)"),
                {"t": seeded_ab.team, "u": seeded_ab.b},
            )
        assert e.value.orig.sqlstate == "42501"


def test_recall_plan_keeps_scope_index_condition(app_engine, seeded_ab):
    with rls.connect(app_engine, tenant=seeded_ab.a, user=seeded_ab.a) as c:
        c.execute(sa.text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(
            c.execute(
                sa.text(
                    "EXPLAIN SELECT * FROM agents_memory.memories WHERE tenant = :a AND user_id = :a"
                ),
                {"a": seeded_ab.a},
            ).scalars()
        )
    # The policy is an InitPlan (evaluated once), never a per-row SubPlan, and the scope stays an
    # index condition. On a small table the planner may pick memories_kind_idx (same tenant, user_id prefix).
    assert "Index Cond: ((tenant = " in plan and "SubPlan" not in plan
