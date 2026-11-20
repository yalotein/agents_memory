"""Seed helpers shared by the retention test modules.

``test_retention.py`` and ``test_retention_job.py`` seed teams, policies and
memories through these direct inserts (as the owner) on the rolled-back ``conn`` fixture.
Nothing here is collected as a test.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa

from extensions.memory._repo_test_support import owner_seed

OWNER = "u_ret_owner"


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


@owner_seed
def _seed_team(
    conn: sa.Connection, *, team: str, owner: str = OWNER, members: tuple[str, ...] = ()
) -> None:
    """One team row plus an owner membership (and optional plain members)."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:tenant, 'retention test team', :owner)
            """
        ),
        {"tenant": team, "owner": owner},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:tenant, :owner, 'owner', :owner)
            """
        ),
        {"tenant": team, "owner": owner},
    )
    for member in members:
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memberships
                    (tenant, user_id, role, created_by)
                VALUES (:tenant, :user_id, 'member', :owner)
                """
            ),
            {"tenant": team, "user_id": member, "owner": owner},
        )


@owner_seed
def _seed_policy(conn: sa.Connection, *, team: str, days: int = 30) -> None:
    """Insert a policy row directly (set_team_retention has its own tests)."""
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.team_policies (tenant, retention_days, set_by)
            VALUES (:tenant, :days, :owner)
            """
        ),
        {"tenant": team, "days": days, "owner": OWNER},
    )


@owner_seed
def _seed_memory(
    conn: sa.Connection,
    *,
    tenant: str,
    user_id: str,
    age_days: int = 90,
    status: str = "active",
    content: str | None = None,
    namespace: str = "default",
    thread_id: str = "retention-thread",
) -> dict:
    """One recorded-memory row pair (ledger event + projection).

    Returns the ids the assertions key on. ``age_days`` sets created_at
    explicitly — ``forget`` bumps ``updated_at``, so retention MUST key on
    ``created_at`` and these seeds pin that.
    """
    memory_id = uuid.uuid4()
    event_id = uuid.uuid4()
    investigation_id = uuid.uuid4()
    created = datetime.now(UTC) - timedelta(days=age_days)
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version, payload)
            VALUES (:event_id, :investigation_id, :tenant, :user_id,
                    'memory_recorded', 1, '{}'::jsonb)
            """
        ),
        {
            "event_id": str(event_id),
            "investigation_id": str(investigation_id),
            "tenant": tenant,
            "user_id": user_id,
        },
    )
    content_id = None
    if content is not None:
        content_id = conn.execute(
            sa.text(
                "INSERT INTO agents_memory.claim_content (content, tenant) "
                "VALUES (:content, :tenant) RETURNING id"
            ),
            {"content": content, "tenant": tenant},  # writers stamp the owning tenant (0018)
        ).scalar_one()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memories
                (id, tenant, user_id, investigation_id, namespace, thread_id,
                 kind, content, tags, event_id, status, content_id,
                 created_at, updated_at)
            VALUES
                (:memory_id, :tenant, :user_id, :investigation_id, :namespace,
                 :thread_id, 'note', :content, '{}'::jsonb, :event_id, :status,
                 :content_id, :created, :created)
            """
        ),
        {
            "memory_id": str(memory_id),
            "tenant": tenant,
            "user_id": user_id,
            "investigation_id": str(investigation_id),
            "namespace": namespace,
            "thread_id": thread_id,
            "content": content,
            "event_id": str(event_id),
            "status": status,
            "content_id": str(content_id) if content_id else None,
            "created": created,
        },
    )
    return {
        "memory_id": str(memory_id),
        "event_id": str(event_id),
        "investigation_id": str(investigation_id),
        "content_id": str(content_id) if content_id else None,
        "created_at": created,
    }
