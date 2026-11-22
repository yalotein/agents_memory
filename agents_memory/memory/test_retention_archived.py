"""Archived teams: the next retention run purges everything (P3-8, CRIT-06).

``team_lifecycle.archive_team`` sets a 1-day policy; ``enforce_team_retention``
then treats an archived team's windows as zero, deletes every tenant row of the
team and, on a clean complete run, both bound RAGFlow datasets and their
bindings. The ``investigation_events`` ledger survives. Real QA Postgres on the
rolled-back ``conn`` fixture from ``conftest.py``; RAGFlow is the recording
``CorpusStubIndex``.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from agents_memory.memory import retention, scope_datasets, team_lifecycle
from agents_memory.memory.test_retention import _seed_memory
from agents_memory.memory.test_retention_annotations import _annotation
from agents_memory.memory.test_retention_corpus import (
    OWNER,
    CorpusStubIndex,
    _doc,
    _fresh_epoch,
    _seed_team,
    _team_id,
    requires_db,
)

_TABLES = (
    "memories",
    "claim_provenance",
    "sources",
    "findings",
    "ruled_out",
    "prompt_templates",
    "document_annotations",
)


# Archived teams are purged by the retention job over the owner DSN (decision 16).
pytestmark = pytest.mark.usefixtures("conn_as_owner")


def _tenant_rows(conn: sa.Connection, team: str) -> int:
    return sum(
        conn.execute(
            sa.text(f"SELECT count(*) FROM agents_memory.{t} WHERE tenant = :t"), {"t": team}
        ).scalar_one()
        for t in _TABLES
    )


def _archived_team(conn: sa.Connection) -> tuple[str, CorpusStubIndex, list[str]]:
    """An archived team with a fresh memory, document, annotation, template,
    finding and claim, and both datasets bound."""
    team = _team_id()
    _seed_team(conn, team=team)
    mem = _seed_memory(conn, tenant=team, user_id=OWNER, age_days=0)
    params = {"t": team, "u": OWNER, "inv": mem["investigation_id"], "ev": mem["event_id"]}
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.findings (investigation_id, tenant, user_id, event_id, summary)"
            " VALUES (:inv, :t, :u, :ev, 'f')"
        ),
        params,
    )
    content_id = conn.execute(
        sa.text("INSERT INTO agents_memory.claim_content (content) VALUES ('c') RETURNING id")
    ).scalar_one()
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.claim_provenance"
            " (investigation_id, tenant, user_id, event_id, claim, claim_id, content_id)"
            " VALUES (:inv, :t, :u, :ev, 'claim', md5('claim'), :c)"
        ),
        {**params, "c": content_id},
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.prompt_templates"
            " (id, tenant, owner_user_id, scope, team_tenant, name, prompt)"
            " VALUES (:id, :t, :u, 'team', :t, 'tpl', 'p')"
        ),
        {**params, "id": str(uuid.uuid4())},
    )
    tag = uuid.uuid4().hex[:12]
    datasets = [f"ds-doc-{tag}", f"ds-mem-{tag}"]
    scope_datasets.bind_dataset(conn, team, datasets[0], "documents")
    scope_datasets.bind_dataset(conn, team, datasets[1], "memory")
    _annotation(conn, team, "doc-1", dataset_id=datasets[0])
    index = CorpusStubIndex(
        [_doc("doc-1", name="d", create_time=_fresh_epoch())], dataset_id=datasets[0]
    )
    team_lifecycle.archive_team(conn, team_id=team, confirm_name=team, by=OWNER)
    return team, index, datasets


@requires_db
def test_archived_team_purged_completely(conn: sa.Connection) -> None:
    team, index, datasets = _archived_team(conn)
    s = retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)
    assert s["archived"] and s["datasets_deleted"] == 2 and s["failures"] == 0
    assert (
        s["memories"] == 1 and s["documents"] == 1 and s["failures"] == 0 and s["rows_purged"] == 3
    )
    assert _tenant_rows(conn, team) == 0 and scope_datasets.bound_datasets(conn, team) == {}
    assert index.deleted_datasets == datasets
    ledger = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.investigation_events WHERE tenant = :t"),
        {"t": team},
    ).scalar_one()
    assert ledger > 0  # the audit ledger survives the purge
    again = retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)
    assert again["datasets_deleted"] == 0 and again["rows_purged"] == 0


@requires_db
def test_archived_dry_run_touches_nothing(conn: sa.Connection) -> None:
    team, index, datasets = _archived_team(conn)
    before = _tenant_rows(conn, team)
    s = retention.enforce_team_retention(conn, index, team=team, actor="ops")
    assert s["archived"] and s["dry_run"] and s["memories"] == 1 and s["documents"] == 1
    assert s["rows_purged"] == before - 1 and s["datasets_deleted"] == 2  # would-be counts
    assert (
        _tenant_rows(conn, team) == before
        and index.deleted_datasets == []
        and index.delete_calls == []
    )
    assert scope_datasets.bound_datasets(conn, team) == {
        "documents": datasets[0],
        "memory": datasets[1],
    }


@requires_db
def test_dataset_delete_failure_keeps_binding(conn: sa.Connection) -> None:
    team, index, datasets = _archived_team(conn)
    index.fail_datasets = {datasets[1]}
    s = retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)
    assert s["datasets_deleted"] == 1 and _tenant_rows(conn, team) == 0
    assert scope_datasets.bound_datasets(conn, team) == {"memory": datasets[1]}
    index.fail_datasets = set()
    assert (
        retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)[
            "datasets_deleted"
        ]
        == 1
    )
    assert scope_datasets.bound_datasets(conn, team) == {}


@requires_db
def test_corpus_failure_keeps_both_datasets(conn: sa.Connection) -> None:
    team, index, _ = _archived_team(conn)
    index.fail_documents = {"doc-1"}
    s = retention.enforce_team_retention(conn, index, team=team, actor="ops", dry_run=False)
    assert s["failures"] == 1 and s["datasets_deleted"] == 0 and index.deleted_datasets == []
    assert len(scope_datasets.bound_datasets(conn, team)) == 2
