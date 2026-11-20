"""All-teams retention job (P6-6): ``enforce_all`` and the ``main`` entry point.

Real QA Postgres on the rolled-back ``conn`` fixture from ``conftest.py``;
RAGFlow is absent (``None``) or a tiny recording fake.
"""

from __future__ import annotations

import sqlalchemy as sa

from extensions.memory import scope_datasets
from extensions.memory._repo_test_support import requires_db
from extensions.memory._retention_test_support import (
    _seed_memory,
    _seed_policy,
    _seed_team,
    _team_id,
)
from extensions.memory.retention_job import enforce_all, exit_code, main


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
    scope_datasets.bind_dataset(conn, team, f"ds-{team}", "documents")  # retention lists bound datasets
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
