"""Migration 0022: am_member_role, the lookup agents-debate's context gate calls (no grants)."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from _repo_test_support import _seed_team

from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

pytestmark = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
_DIR = Path(__file__).resolve().parent / "migrations"


@pytest.fixture
def migrate_conn():
    assert _MIGRATE_URL
    engine = sa.create_engine(_MIGRATE_URL, connect_args={"connect_timeout": 5})
    connection = engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()


def _role(conn, tenant, user):
    return conn.execute(
        sa.text("SELECT agents_memory.am_member_role(:t, :u)"), {"t": tenant, "u": user}
    ).scalar()


def test_member_role_answers_live_and_skips_archived_teams(migrate_conn):
    team = _seed_team(migrate_conn, {"u_owner": "owner", "u_member": "member"})
    assert [_role(migrate_conn, team, u) for u in ("u_owner", "u_member", "u_other")] == [
        "owner",
        "member",
        None,
    ]
    migrate_conn.execute(
        sa.text("UPDATE agents_memory.teams SET archived_at = now() WHERE tenant = :t"), {"t": team}
    )
    assert _role(migrate_conn, team, "u_owner") is None


def test_member_role_is_a_narrow_definer_with_no_grants(migrate_conn):
    row = migrate_conn.execute(
        sa.text("""SELECT p.prosecdef, pg_get_userbyid(p.proowner) AS owner, p.proconfig,
        has_function_privilege('am_app', p.oid, 'EXECUTE') AS app,
        has_function_privilege('public', p.oid, 'EXECUTE') AS pub, p.proacl::text AS acl
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'agents_memory' AND p.proname = 'am_member_role'""")
    ).one()
    assert (
        row.prosecdef
        and row.owner == "am_migrate"
        and row.proconfig == ["search_path=pg_catalog, pg_temp"]
    )
    assert not row.app and not row.pub
    # The owner, plus am_maint by provision's default privileges; agents-debate provision adds ad_migrate.
    assert {e.split("=")[0] for e in row.acl.strip("{}").split(",")} <= {"am_migrate", "am_maint"}
    sql = (_DIR / "0022_debate_tenant.sql").read_text()
    assert not [ln for ln in sql.splitlines() if ln.lstrip().upper().startswith("GRANT")]


def test_rollback_drops_the_function(migrate_conn):
    migrate_conn.exec_driver_sql((_DIR / "rollback" / "0022_debate_tenant.down.sql").read_text())
    assert (
        migrate_conn.execute(
            sa.text("SELECT to_regprocedure('agents_memory.am_member_role(text, text)')")
        ).scalar()
        is None
    )
