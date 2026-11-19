"""Migration 0009 and tenant isolation for reusable prompt templates."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import Identity
from extensions.memory import accounts, prompt_templates, teams
from extensions.memory._dsn import APP_DSN_ENV, MIGRATE_DSN_ENV, resolve_dsn
from extensions.memory.errors import MemoryError, MemoryErrorCode

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

requires_db = pytest.mark.skipif(_APP_URL is None, reason="requires explicit isolated QA database")
requires_migrate_db = pytest.mark.skipif(
    _MIGRATE_URL is None, reason="requires explicit isolated QA database"
)
MIGRATION = Path(__file__).resolve().parent / "migrations" / "0009_prompt_templates.sql"


@pytest.fixture(scope="module")
def engine():
    assert _APP_URL
    value = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    yield value
    value.dispose()


@pytest.fixture
def conn(engine):
    connection = engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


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
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


def _user() -> str:
    return f"prompt-test-{uuid.uuid4().hex}"


@requires_db
def test_prompt_template_ddl_shape_and_personal_scope(conn):
    columns = {
        row.column_name
        for row in conn.execute(
            sa.text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='agents_memory' AND table_name='prompt_templates'"
            )
        )
    }
    assert columns == {
        "id",
        "tenant",
        "owner_user_id",
        "scope",
        "team_tenant",
        "name",
        "prompt",
        "created_at",
        "updated_at",
    }

    owner, stranger = _user(), _user()
    identity = Identity(tenant=owner, user=owner)
    created = prompt_templates.create_template(conn, identity, "Assistant", "Be precise.")
    assert (
        prompt_templates.get_template(conn, identity, created["template_id"])["prompt"]
        == "Be precise."
    )
    assert prompt_templates.list_templates(conn, identity)["templates"][0]["scope"] == "personal"
    assert (
        prompt_templates.list_templates(conn, Identity(tenant=stranger, user=stranger))["templates"]
        == []
    )
    with pytest.raises(MemoryError) as missing:
        prompt_templates.get_template(
            conn, Identity(tenant=stranger, user=stranger), created["template_id"]
        )
    assert missing.value.code == MemoryErrorCode.NOT_FOUND


@requires_db
def test_team_scope_membership_visibility_and_owner_controls(conn):
    owner, member, outsider = _user(), _user(), _user()
    team = teams.create_team(conn, display_name="Prompt QA", created_by=owner)["tenant"]
    accounts.ensure_pending(conn, member)  # members need an account (0014)
    teams.add_member(conn, team=team, user_id=member, created_by=owner)
    owner_identity = Identity(tenant=team, user=owner)
    member_identity = Identity(tenant=team, user=member)
    created = prompt_templates.create_template(conn, owner_identity, "Shared", "Use the evidence.")

    assert (
        prompt_templates.list_templates(conn, member_identity)["templates"][0]["name"] == "Shared"
    )
    with pytest.raises(MemoryError) as denied_update:
        prompt_templates.update_template(
            conn, member_identity, created["template_id"], name="Changed", prompt="Changed"
        )
    assert denied_update.value.code == MemoryErrorCode.NOT_FOUND
    outsider_identity = Identity(tenant=outsider, user=outsider)
    with pytest.raises(MemoryError) as hidden:
        prompt_templates.get_template(conn, outsider_identity, created["template_id"])
    assert hidden.value.code == MemoryErrorCode.NOT_FOUND

    updated = prompt_templates.update_template(
        conn, owner_identity, created["template_id"], name="Shared v2", prompt="Cite evidence."
    )
    assert updated["name"] == "Shared v2"
    assert prompt_templates.delete_template(conn, owner_identity, created["template_id"])["deleted"]
    assert prompt_templates.list_templates(conn, member_identity)["templates"] == []


@requires_db
def test_duplicate_name_and_validation_are_closed_domain_errors(conn):
    owner = _user()
    identity = Identity(tenant=owner, user=owner)
    prompt_templates.create_template(conn, identity, "Unique", "Prompt one")
    with pytest.raises(MemoryError) as duplicate, conn.begin_nested():
        prompt_templates.create_template(conn, identity, "Unique", "Prompt two")
    assert duplicate.value.code == MemoryErrorCode.CONFLICT
    with pytest.raises(MemoryError) as invalid:
        prompt_templates.create_template(conn, identity, "  ", "Prompt")
    assert invalid.value.code == MemoryErrorCode.VALIDATION_ERROR


@requires_migrate_db
def test_migration_0009_is_idempotent(migrate_conn):
    sql = MIGRATION.read_text()
    with migrate_conn.begin_nested():
        migrate_conn.exec_driver_sql(sql)
        migrate_conn.exec_driver_sql(sql)
