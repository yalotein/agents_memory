"""P3-7 retention: annotation purges with the document, by age and as orphans.

Split from ``test_retention_corpus.py`` (500-line limit); same stubs and seeds.
Real QA Postgres on the rolled-back ``conn`` fixture from ``conftest.py``.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import owner_seed

from agents_memory.memory import retention
from agents_memory.memory.test_retention_corpus import (
    ACTOR,
    DATASET,
    DAYS,
    OWNER,
    CorpusStubIndex,
    NoopCorpusIndex,
    _doc,
    _expired_epoch,
    _fresh_epoch,
    _seed_policy,
    _seed_team,
    _team_id,
    requires_db,
)

# --------------------------------------------------------------------------
# P3-7: annotation purges (with the document, by age, as orphans).
# --------------------------------------------------------------------------


@owner_seed
def _annotation(
    conn: sa.Connection,
    team: str,
    document_id: str,
    *,
    dataset_id: str = DATASET,
    age_days: int = 0,
) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.document_annotations "
            "(annotation_id, tenant, author_user_id, dataset_id, document_id, body, "
            " visibility, created_at) "
            "VALUES (:id, :t, :a, :ds, :doc, 'note', 'team', now() - make_interval(days => :age))"
        ),
        {
            "id": str(uuid.uuid4()),
            "t": team,
            "a": OWNER,
            "ds": dataset_id,
            "doc": document_id,
            "age": age_days,
        },
    )


@owner_seed
def _annotation_docs(conn: sa.Connection, team: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            sa.text(
                "SELECT document_id FROM agents_memory.document_annotations "
                "WHERE tenant = :t ORDER BY document_id"
            ),
            {"t": team},
        )
    ]


@requires_db
def test_purges_annotations_of_expired_document(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team, document_days=DAYS)
    _annotation(conn, team, "doc-old")
    _annotation(conn, team, "doc-new")
    index = CorpusStubIndex(
        [
            _doc("doc-old", name="old", create_time=_expired_epoch()),
            _doc("doc-new", name="new", create_time=_fresh_epoch()),
        ]
    )

    dry = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR)
    assert dry["dry_run"] is True and dry["documents"] == 1
    assert dry["annotations_purged"] == 1 and dry["failures"] == 0
    assert index.delete_calls == [] and len(_annotation_docs(conn, team)) == 2

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert s["annotations_purged"] == 1 and s["documents"] == 1 and s["failures"] == 0
    assert _annotation_docs(conn, team) == ["doc-new"]


@requires_db
def test_aged_annotations_purged_with_noop_index(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-a", age_days=40)
    _annotation(conn, team, "doc-b", age_days=1)

    s = retention.enforce_team_retention(
        conn, NoopCorpusIndex(), team=team, actor=ACTOR, dry_run=False
    )

    assert s["annotations_purged"] == 1
    assert _annotation_docs(conn, team) == ["doc-b"]


@requires_db
@pytest.mark.parametrize("complete", [True, False])
def test_orphan_sweep_only_when_listing_complete(conn: sa.Connection, complete: bool) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-gone")
    _annotation(conn, team, "doc-live")
    index = CorpusStubIndex(
        [_doc("doc-live", name="l", create_time=_fresh_epoch())], complete=complete
    )

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    if complete:
        assert s["annotations_purged"] == 1 and _annotation_docs(conn, team) == ["doc-live"]
    else:
        assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == [
            "doc-gone",
            "doc-live",
        ]


@requires_db
def test_orphan_sweep_keeps_other_dataset_annotations(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-x", dataset_id="ds-other")
    index = CorpusStubIndex([], dataset_id="ds-a")

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == ["doc-x"]


@requires_db
def test_no_policy_keeps_annotations(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _annotation(conn, team, "doc-a", age_days=400)

    s = retention.enforce_team_retention(
        conn, CorpusStubIndex([]), team=team, actor=ACTOR, dry_run=False
    )

    assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == ["doc-a"]
