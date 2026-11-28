"""All-teams retention job (P6-6): ``enforce_all`` and the ``main`` entry point.

Real QA Postgres on the rolled-back ``conn`` fixture from ``conftest.py``;
RAGFlow is absent (``None``) or a tiny recording fake.
"""

from __future__ import annotations

import importlib
import os

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db, set_rls_tables
from _retention_test_support import (
    _seed_memory,
    _seed_policy,
    _seed_team,
    _team_id,
)

from agents_memory.memory import scope_datasets
from agents_memory.memory._dsn import MAINT_DSN_ENV
from agents_memory.memory.retention_job import enforce_all, exit_code, main

# The job runs over the owner DSN (decision 16): its tests on ``conn`` run as the owner.
pytestmark = pytest.mark.usefixtures("conn_as_owner")


class _FailingIndex:
    """A live-looking index whose memory deletes fail and whose corpus listing raises."""

    is_noop = False

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        raise RuntimeError("RAGFlow is down")

    def list_corpus_documents(self, tenant: str, **_kw) -> dict:
        raise RuntimeError("secret detail that must not be echoed")


@requires_db
def test_enforce_all_covers_every_team_with_a_policy(conn: sa.Connection) -> None:
    a, b, c = _team_id(), _team_id(), _team_id()
    for team in (a, b, c):
        _seed_team(conn, team=team, owner="u_o")
    _seed_policy(conn, team=a, days=30)
    _seed_policy(conn, team=b, days=30)
    out = enforce_all(conn, None, actor="ops-retention")
    teams = {s["team"] for s in out["teams"]}
    assert {a, b} <= teams and c not in teams and out["failed"] == []
    assert all(s["dry_run"] is False for s in out["teams"])
    assert exit_code(out) == 0


@requires_db
def test_failures_are_reported_per_team(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner="u_o")
    _seed_policy(conn, team=team, days=30)
    _seed_memory(conn, tenant=team, user_id="u_o", age_days=90)
    scope_datasets.bind_dataset(
        conn, team, f"ds-{team}", "documents"
    )  # retention lists bound datasets
    out = enforce_all(conn, _FailingIndex(), actor="ops-retention")
    assert {"team": team, "error": "RuntimeError"} in out["failed"]
    assert "secret detail" not in str(out)
    assert exit_code(out) == 1


@requires_db
def test_a_summary_with_failures_is_reported(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team, owner="u_o")
    _seed_policy(conn, team=team, days=30)
    _seed_memory(conn, tenant=team, user_id="u_o", age_days=90)
    # No index: every expired row is an index failure and stays for the next run.
    out = enforce_all(conn, None, actor="ops-retention")
    assert {"team": team, "error": "failures"} in out["failed"]
    assert exit_code(out) == 1


def test_bad_actor_is_a_usage_error() -> None:
    assert main(["--by", "bad id"]) == 2


def test_live_index_without_tenant_settings_cannot_report_success(monkeypatch, capsys) -> None:
    """RAGFlow configured but no key ring or salt: exit 2 before any team runs (MTO-01)."""
    from agents_memory.memory import retention_job

    monkeypatch.setenv("RAGFLOW_API_KEY", "throwaway-test-key")
    monkeypatch.delenv("AM_RAGFLOW_TOKEN_KEYS", raising=False)
    monkeypatch.delenv("AM_RAGFLOW_TENANT_SALT", raising=False)
    monkeypatch.setattr(retention_job, "_engine", lambda: sa.create_engine("sqlite://"))
    monkeypatch.setattr(
        retention_job, "enforce_all", lambda *a, **k: {"teams": [], "purged": 0, "failed": []}
    )
    assert main(["--by", "ops-retention"]) == 2
    assert "AM_RAGFLOW_TOKEN_KEYS" in capsys.readouterr().err


MAINT = [
    "retention_job",
    "index_outbox",
    "move_projections",
    "ragflow_tenants_cli",
    "ragflow_migrate",
    "ragflow_migrate_chats",
]


def _seed_policy_team(conn: sa.Connection, *, days: int) -> str:
    team = _team_id()
    _seed_team(conn, team=team, owner="u_o")
    _seed_policy(conn, team=team, days=days)
    return team


@pytest.fixture
def owner_conn_with_rls(owner_engine: sa.Engine):
    """An owner transaction with RLS enabled inside it, rolled back."""
    connection = owner_engine.connect()
    trans = connection.begin()
    try:
        set_rls_tables(connection, enabled=True)
        yield connection
    finally:
        trans.rollback()
        connection.close()


@requires_db
@pytest.mark.parametrize("name", MAINT)
def test_maintenance_engine_is_the_owner(name: str) -> None:
    eng = importlib.import_module(f"agents_memory.memory.{name}")._engine()
    try:
        with eng.connect() as c:
            # am_maint when its DSN is configured, else the migration-DSN fallback
            expected = "am_maint" if os.environ.get(MAINT_DSN_ENV) else "am_migrate"
            assert c.execute(sa.text("SELECT current_user")).scalar() == expected
    finally:
        eng.dispose()


@requires_db
def test_enforce_all_over_app_role_fails_closed(rls_conn: sa.Connection) -> None:
    with as_owner(rls_conn):
        _seed_policy_team(rls_conn, days=30)
    assert enforce_all(rls_conn, None, actor="ops-retention")["teams"] == []


@requires_db
def test_enforce_all_over_owner_covers_policy_teams(owner_conn_with_rls: sa.Connection) -> None:
    a = _seed_policy_team(owner_conn_with_rls, days=30)
    b = _seed_policy_team(owner_conn_with_rls, days=30)
    out = enforce_all(owner_conn_with_rls, None, actor="ops-retention")
    assert {a, b} <= {s["team"] for s in out["teams"]}
