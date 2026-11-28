"""Fixtures for the acceptance-kit tests that touch the real QA Postgres."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator

import pytest
import sqlalchemy as sa

from agents_memory.memory import db
from agents_memory.memory._dsn import to_sqlalchemy_url


@pytest.fixture(scope="module")
def qa_engine() -> Iterator[sa.Engine]:
    # The owner, as the suite's cleanup uses (cleanup.owner_engine): the sweep crosses tenants under RLS.
    engine = db.create_engine(to_sqlalchemy_url(os.environ["AGENTS_MEMORY_MIGRATE_DSN"]))
    yield engine
    engine.dispose()


@pytest.fixture
def seed_team(qa_engine: sa.Engine) -> Iterator[Callable[..., str]]:
    """``seed_team(owner, members) -> team_id``: raw ``teams`` and ``memberships`` rows, removed afterwards."""
    made: list[str] = []

    def seed(*, owner: str, members: list[str]) -> str:
        team = f"team_{uuid.uuid4().hex}"
        made.append(team)
        with qa_engine.begin() as c:
            c.exec_driver_sql(
                "INSERT INTO agents_memory.teams(tenant, display_name, created_by)"
                " VALUES (%s, 'acc seed', %s)",
                (team, owner),
            )
            for user, role in [(owner, "owner"), *((m, "member") for m in members)]:
                c.exec_driver_sql(
                    "INSERT INTO agents_memory.memberships(tenant, user_id, role, created_by)"
                    " VALUES (%s, %s, %s, %s)",
                    (team, user, role, owner),
                )
        return team

    yield seed
    with qa_engine.begin() as c:
        for team in made:
            c.exec_driver_sql("DELETE FROM agents_memory.memberships WHERE tenant = %s", (team,))
            c.exec_driver_sql(
                "DELETE FROM agents_memory.membership_events WHERE tenant = %s", (team,)
            )
            c.exec_driver_sql("DELETE FROM agents_memory.teams WHERE tenant = %s", (team,))
