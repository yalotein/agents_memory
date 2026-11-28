"""``/am/v1`` team delete (archive) and retention runs (P4-6)."""

from __future__ import annotations

import _teams_api_support
import pytest
from _teams_api_support import requires_db

from agents_memory.memory.test_retention import _seed_memory, _seed_policy

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


@pytest.fixture
def owner(world):
    return world.client("arch-owner")


@pytest.fixture
def team_id(world, owner):
    return world.team(owner, name="Acme Pilot")


@pytest.fixture
def seeded_team(team_id, owner, world):
    with world.engine.begin() as conn:  # the owner engine: seeds bypass row-level security
        _seed_policy(conn, team=team_id, days=30)
        _seed_memory(conn, tenant=team_id, user_id=owner.user_id, age_days=90)
    return team_id


@requires_db
def test_delete_team_requires_exact_name_then_204(owner, team_id):
    r = owner.request("DELETE", f"/am/v1/teams/{team_id}", json={"confirm_name": "acme pilot"})
    assert (
        r.status_code == 400
        and r.json()["error"]["details"]["fields"][0]["field"] == "confirm_name"
    )
    assert (
        owner.request(
            "DELETE", f"/am/v1/teams/{team_id}", json={"confirm_name": "Acme Pilot"}
        ).status_code
        == 204
    )
    assert owner.get(f"/am/v1/teams/{team_id}").json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"
    assert team_id not in [t["team_id"] for t in owner.get("/am/v1/teams").json()["teams"]]


@requires_db
def test_retention_run_dry_by_default_and_confirm_required(owner, seeded_team):
    dry = owner.post(f"/am/v1/teams/{seeded_team}/retention/runs", json={})
    assert dry.status_code == 200 and dry.json()["dry_run"] is True and dry.json()["memories"] >= 1
    assert set(dry.json()) == {
        "dry_run",
        "cutoff",
        "memories",
        "documents",
        "annotations_purged",
        "failures",
    }
    real = owner.post(f"/am/v1/teams/{seeded_team}/retention/runs", json={"dry_run": False})
    assert real.status_code == 400 and real.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    real = owner.post(
        f"/am/v1/teams/{seeded_team}/retention/runs",
        json={"dry_run": False, "confirm_team_id": seeded_team},
    )
    # The index copy goes first, so without RAGFlow the row stays and counts as a failure.
    assert (
        real.status_code == 200 and real.json()["dry_run"] is False and real.json()["memories"] == 1
    )
