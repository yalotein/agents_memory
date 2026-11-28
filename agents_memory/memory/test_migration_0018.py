"""Migration 0018: inert RLS preparation (DDL in a rolled-back owner transaction)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn
from agents_memory.memory.rls import RLS_EXEMPT_TABLES

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

pytestmark = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION = _DIR / "0018_rls_prepare.sql"
DOWN = _DIR / "rollback" / "0018_rls_prepare.down.sql"
DOWN_0019 = _DIR / "rollback" / "0019_rls_enable.down.sql"


@pytest.fixture(scope="module")
def migrate_engine():
    assert _MIGRATE_URL
    value = sa.create_engine(_MIGRATE_URL, connect_args={"connect_timeout": 5})
    yield value
    value.dispose()


@pytest.fixture
def migrate_conn(migrate_engine):
    connection = migrate_engine.connect()
    transaction = connection.begin()
    connection.exec_driver_sql(DOWN_0019.read_text())  # the 0018 state: RLS off (no-op before 0019)
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


def _memory_with_content(conn, tenant: str, content_id=None):
    """Insert a memory row (and its event) for ``tenant``; returns the content id."""
    if content_id is None:
        content_id = conn.execute(
            sa.text("INSERT INTO agents_memory.claim_content (content) VALUES ('x') RETURNING id")
        ).scalar_one()
    inv = uuid.uuid4()
    event = conn.execute(
        sa.text(
            "INSERT INTO agents_memory.investigation_events (investigation_id, tenant, user_id, verb)"
            " VALUES (:i, :t, :t, 'remember') RETURNING id"
        ),
        {"i": inv, "t": tenant},
    ).scalar_one()
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memories (tenant, user_id, investigation_id, thread_id, "
            "kind, event_id, content_id)"
            " VALUES (:t, :t, :i, 'th', 'note', :e, :c)"
        ),
        {"t": tenant, "i": inv, "e": event, "c": content_id},
    )
    return content_id


def test_definer_functions_are_narrow(migrate_conn):
    rows = migrate_conn.execute(
        sa.text("""SELECT p.proname, p.prosecdef, pg_get_userbyid(p.proowner) AS owner,
        p.proconfig, has_function_privilege('am_app', p.oid, 'EXECUTE') AS app,
        has_function_privilege('public', p.oid, 'EXECUTE') AS pub
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'agents_memory' AND p.proname IN ('am_key_lookup', 'am_is_member')""")
    ).all()
    assert {r.proname for r in rows} == {"am_key_lookup", "am_is_member"}
    assert all(
        r.prosecdef
        and r.owner == "am_migrate"
        and r.proconfig == ["search_path=pg_catalog, pg_temp"]
        and r.app
        and not r.pub
        for r in rows
    )


def test_set_context_checks_only_under_rls(migrate_conn):
    team = f"team_{uuid.uuid4().hex}"
    migrate_conn.execute(sa.text("SET LOCAL ROLE am_app"))
    migrate_conn.execute(
        sa.text("SELECT agents_memory.am_set_context(:t, 'u1')"), {"t": team}
    )  # RLS off: inert
    assert migrate_conn.execute(sa.text("SELECT agents_memory.am_tenant()")).scalar() == team
    migrate_conn.execute(
        sa.text(
            "RESET ROLE; ALTER TABLE agents_memory.memories ENABLE ROW LEVEL SECURITY; SET LOCAL ROLE am_app"
        )
    )
    for tenant, ok in [(team, False), ("u2", False), ("u1", True), (None, True)]:
        sp = migrate_conn.begin_nested()
        call = sa.text("SELECT agents_memory.am_set_context(:t, 'u1')")
        if ok:
            migrate_conn.execute(call, {"t": tenant})
        else:
            with pytest.raises(sa.exc.DBAPIError, match="no memory scope") as exc:
                migrate_conn.execute(call, {"t": tenant})
            assert exc.value.orig.sqlstate == "42501"
        sp.rollback()


def test_column_grants(migrate_conn):
    def priv(table, column):
        return migrate_conn.execute(
            sa.text("SELECT has_column_privilege('am_app', :t, :c, 'UPDATE')"),
            {"t": f"agents_memory.{table}", "c": column},
        ).scalar()

    assert (
        not priv("team_invites", "tenant")
        and not priv("api_keys", "tenant")
        and not priv("memberships", "tenant")
    )
    assert (
        priv("team_invites", "status")
        and priv("api_keys", "revoked_reason")
        and priv("memberships", "role")
    )


def test_every_non_exempt_table_has_an_am_app_policy_and_none_is_enabled(migrate_conn):
    tables = set(
        migrate_conn.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE schemaname='agents_memory'")
        ).scalars()
    )
    covered = set(
        migrate_conn.execute(
            sa.text(
                "SELECT tablename FROM pg_policies WHERE schemaname='agents_memory' AND 'am_app' = ANY(roles)"
            )
        ).scalars()
    )
    assert tables - RLS_EXEMPT_TABLES <= covered
    assert {
        "scope_datasets",
        "ragflow_tenants",
        "ragflow_migration_items",
        "claim_content",
    } <= covered
    assert not covered & RLS_EXEMPT_TABLES
    assert (
        migrate_conn.execute(
            sa.text("""SELECT count(*) FROM pg_class c JOIN pg_namespace n
        ON n.oid=c.relnamespace WHERE n.nspname='agents_memory' AND c.relrowsecurity""")
        ).scalar()
        == 0
    )


def test_backfill_sets_claim_content_tenant(migrate_conn):
    content_id = _memory_with_content(migrate_conn, "u_a")
    migrate_conn.execute(
        sa.text("UPDATE agents_memory.claim_content SET tenant = NULL WHERE id = :c"),
        {"c": content_id},
    )
    migrate_conn.exec_driver_sql(MIGRATION.read_text())
    assert (
        migrate_conn.execute(
            sa.text("SELECT tenant FROM agents_memory.claim_content WHERE id = :c"),
            {"c": content_id},
        ).scalar()
        == "u_a"
    )


def test_shared_content_aborts_backfill(migrate_conn):
    content_id = _memory_with_content(migrate_conn, "u_a")
    _memory_with_content(migrate_conn, "u_b", content_id)
    with pytest.raises(sa.exc.DBAPIError, match="more than one tenant"):
        migrate_conn.exec_driver_sql(MIGRATION.read_text())


def test_shared_scope_trigger_uses_am_is_member(migrate_conn):
    src = migrate_conn.execute(
        sa.text("SELECT prosrc FROM pg_proc WHERE proname = 'api_keys_shared_scope_check'")
    ).scalar()
    assert "am_is_member" in src
    migrate_conn.execute(sa.text("SET LOCAL ROLE am_app"))
    with pytest.raises(sa.exc.DBAPIError, match="shared-scope key rejected"):
        migrate_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, sub, status, tenant_origin)"
                " VALUES (:h, :t, 'u1', 'u1', 'active', 'team')"
            ),
            {"h": uuid.uuid4().hex, "t": f"team_{uuid.uuid4().hex}"},
        )


def test_reapply_is_noop(migrate_conn):
    migrate_conn.exec_driver_sql(MIGRATION.read_text())
    migrate_conn.exec_driver_sql(MIGRATION.read_text())


def test_rollback_then_reapply(migrate_conn):
    migrate_conn.exec_driver_sql(DOWN.read_text())
    assert (
        migrate_conn.execute(
            sa.text("SELECT to_regprocedure('agents_memory.am_key_lookup(text)')")
        ).scalar()
        is None
    )
    assert migrate_conn.execute(
        sa.text("SELECT has_column_privilege('am_app','agents_memory.api_keys','tenant','UPDATE')")
    ).scalar()
    assert (
        migrate_conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_policies WHERE schemaname='agents_memory' AND left(policyname, 3) = 'am_'"
            )
        ).scalar()
        == 0
    )
    migrate_conn.exec_driver_sql(MIGRATION.read_text())


def test_rollback_refuses_while_rls_enabled(migrate_conn):
    migrate_conn.execute(sa.text("ALTER TABLE agents_memory.memories ENABLE ROW LEVEL SECURITY"))
    with pytest.raises(sa.exc.DBAPIError, match="disable RLS first"):
        migrate_conn.exec_driver_sql(DOWN.read_text())
