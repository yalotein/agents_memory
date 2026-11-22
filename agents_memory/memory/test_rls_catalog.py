"""P12-7: the catalog after 0019 - which tables enforce RLS, their policies, and am_app's limits."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db

from agents_memory.memory.rls import RLS_EXEMPT_TABLES

pytestmark = requires_db

PRE_CONTEXT_TABLES = ("accounts", "auth_tokens", "gateway_sessions", "auth_mail_log")


@pytest.fixture
def owner_conn(owner_engine: sa.Engine):
    with owner_engine.connect() as conn:
        yield conn


def _tables(conn: sa.Connection) -> list:
    return conn.execute(
        sa.text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'agents_memory' AND c.relkind = 'r'"
        )
    ).all()


def test_every_table_enforces_rls_except_exempt(owner_conn):
    rows = _tables(owner_conn)
    assert {r.relname for r in rows if not r.relrowsecurity} <= RLS_EXEMPT_TABLES
    assert not any(r.relforcerowsecurity for r in rows)


def test_pre_context_tables_are_exempt_and_readable(owner_conn, engine):
    flags = {r.relname: r.relrowsecurity for r in _tables(owner_conn)}
    assert [t for t in PRE_CONTEXT_TABLES if flags[t]] == []
    with engine.connect() as app:  # am_app, no context set
        for t in PRE_CONTEXT_TABLES:
            app.execute(sa.text(f"SELECT count(*) FROM agents_memory.{t}")).scalar()


def test_every_rls_table_has_an_am_app_policy(owner_conn):
    enforced = {r.relname for r in _tables(owner_conn) if r.relrowsecurity}
    covered = set(
        owner_conn.execute(
            sa.text(
                "SELECT tablename FROM pg_policies WHERE schemaname = 'agents_memory' AND 'am_app'::name = ANY(roles)"
            )
        ).scalars()
    )
    assert enforced and enforced <= covered


def test_am_app_cannot_bypass(owner_conn):
    assert (
        owner_conn.execute(
            sa.text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'am_app'")
        ).scalar()
        is False
    )
    assert (
        owner_conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'agents_memory' AND c.relowner = 'am_app'::regrole"
            )
        ).scalar()
        == 0
    )


def test_no_null_tenant_referenced_content(owner_conn):
    assert (
        owner_conn.execute(
            sa.text(
                "SELECT count(*) FROM agents_memory.claim_content c WHERE c.tenant IS NULL AND ("
                " EXISTS (SELECT 1 FROM agents_memory.memories m WHERE m.content_id = c.id)"
                " OR EXISTS (SELECT 1 FROM agents_memory.claim_provenance p WHERE p.content_id = c.id))"
            )
        ).scalar()
        == 0
    )
