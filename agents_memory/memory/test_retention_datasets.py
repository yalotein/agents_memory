"""P11-7 retention over every documents dataset of a workspace.

``enforce_team_retention`` runs the documents half once per documents row of
``list_workspace_datasets`` (default and named), the age sweep once per run and
the orphan sweep once per completely listed dataset. An archived team's purge
deletes and unbinds every row and retires the tenant only after the last one.
Real QA Postgres on the rolled-back ``conn`` fixture from ``conftest.py``;
RAGFlow is the recording ``CorpusStubIndex``, extended to answer per dataset.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, owner_seed

from agents_memory.memory import retention, scope_datasets, team_lifecycle
from agents_memory.memory.test_retention_annotations import _annotation, _annotation_docs
from agents_memory.memory.test_retention_corpus import (
    DAYS,
    OWNER,
    CorpusStubIndex,
    _doc,
    _expired_epoch,
    _fresh_epoch,
    _seed_policy,
    _seed_team,
    _team_id,
    requires_db,
)

pytestmark = requires_db


class DatasetsStubIndex(CorpusStubIndex):
    """``CorpusStubIndex`` whose listing and deletes are keyed by ``dataset_id``.

    A ``None`` listing stands for a dataset deleted out of band.
    """

    def __init__(
        self, per_dataset: dict[str, list[dict] | None], *, incomplete: set[str] = frozenset()
    ):
        super().__init__([])
        self.per_dataset = {k: None if v is None else list(v) for k, v in per_dataset.items()}
        self.incomplete = set(incomplete)
        self.deleted: set[tuple[str, str]] = set()
        self.on_purge_calls: list[str] = []
        self.tenants = SimpleNamespace(
            on_purge=lambda scope, user=None: self.on_purge_calls.append(scope)
        )

    def list_corpus_documents(self, tenant: str, *, dataset_id: str, **_kw) -> dict | None:
        docs = self.per_dataset.get(dataset_id)
        if docs is None:
            return None
        return {
            "dataset_id": dataset_id,
            "documents": list(docs),
            "complete": dataset_id not in self.incomplete,
        }

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        self.deleted.add((dataset_id, document_id))
        self.per_dataset[dataset_id] = [
            d for d in self.per_dataset[dataset_id] if d["document_id"] != document_id
        ]
        return True


def _d(document_id: str, *, old: bool = False) -> dict:
    return _doc(
        document_id, name=document_id, create_time=_expired_epoch() if old else _fresh_epoch()
    )


@owner_seed
def _rows_for_workspace(conn: sa.Connection, team: str) -> int:
    return conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.scope_datasets WHERE workspace_id = :t"),
        {"t": team},
    ).scalar_one()


@owner_seed
def _bind_two(conn: sa.Connection, team: str) -> tuple[str, str]:
    """Bind the default dataset and one named dataset; returns their ids."""
    tag = uuid.uuid4().hex[:12]
    ds_def, ds_n = f"ds-def-{tag}", f"ds-n-{tag}"
    scope_datasets.bind_dataset(conn, team, ds_def, "documents")
    assert scope_datasets.insert_workspace_dataset(
        conn, workspace_id=team, key=tag, dataset_id=ds_n, name="Named", created_by=OWNER
    )
    return ds_def, ds_n


@pytest.fixture
def team(conn: sa.Connection) -> tuple[str, str, str]:
    t = _team_id()
    _seed_team(conn, team=t)
    _seed_policy(conn, team=t, document_days=DAYS, dataset=None)
    return (t, *_bind_two(conn, t))


@pytest.fixture
def archived_team(conn: sa.Connection) -> tuple[str, str, str, str]:
    t = _team_id()
    _seed_team(conn, team=t)
    ds_def, ds_n = _bind_two(conn, t)
    ds_mem = f"ds-mem-{uuid.uuid4().hex[:12]}"
    with as_owner(conn):
        scope_datasets.bind_dataset(conn, t, ds_mem, "memory")
        team_lifecycle.archive_team(conn, team_id=t, confirm_name=t, by=OWNER)
    return t, ds_def, ds_n, ds_mem


def test_documents_purged_in_every_dataset(conn, team):
    t, ds_def, ds_n = team
    idx = DatasetsStubIndex({ds_def: [_d("d1", old=True)], ds_n: [_d("d2", old=True), _d("d3")]})
    s = retention.enforce_team_retention(conn, idx, team=t, actor=OWNER, dry_run=False)
    assert (s["datasets"], s["documents"], s["failures"]) == (2, 2, 0)
    assert idx.deleted == {(ds_def, "d1"), (ds_n, "d2")}


def test_orphan_sweep_is_per_dataset(conn, team):
    t, ds_def, ds_n = team
    _annotation(conn, t, "d1", dataset_id=ds_def)
    _annotation(conn, t, "d9", dataset_id=ds_n)  # d9 listed only in ds_n
    idx = DatasetsStubIndex({ds_def: [_d("d1")], ds_n: [_d("d9")]})
    retention.enforce_team_retention(conn, idx, team=t, actor=OWNER, dry_run=False)
    assert set(_annotation_docs(conn, t)) == {"d1", "d9"}


def test_incomplete_listing_skips_that_datasets_sweep(conn, team):
    t, ds_def, ds_n = team
    _annotation(conn, t, "gone-def", dataset_id=ds_def)
    _annotation(conn, t, "gone-n", dataset_id=ds_n)
    idx = DatasetsStubIndex({ds_def: [_d("d1")], ds_n: [_d("d2")]}, incomplete={ds_n})
    s = retention.enforce_team_retention(conn, idx, team=t, actor=OWNER, dry_run=False)
    assert s["annotations_purged"] == 1 and _annotation_docs(conn, t) == ["gone-n"]


def test_dry_run_counts_aged_annotations_once(conn, team):
    t, ds_def, ds_n = team
    _annotation(conn, t, "gone", dataset_id=ds_def, age_days=DAYS * 10)  # aged and an orphan
    idx = DatasetsStubIndex({ds_def: [_d("d1")], ds_n: [_d("d2")]})
    s = retention.enforce_team_retention(conn, idx, team=t, actor=OWNER)
    assert s["dry_run"] and s["datasets"] == 2 and s["annotations_purged"] == 1
    assert _annotation_docs(conn, t) == ["gone"] and idx.deleted == set()
    real = retention.enforce_team_retention(conn, idx, team=t, actor=OWNER, dry_run=False)
    assert real["annotations_purged"] == 1 and _annotation_docs(conn, t) == []


def test_deleted_named_dataset_is_skipped(conn, team):
    t, ds_def, ds_n = team
    idx = DatasetsStubIndex({ds_def: [_d("d1", old=True)], ds_n: None})
    s = retention.enforce_team_retention(conn, idx, team=t, actor=OWNER, dry_run=False)
    assert s["failures"] == 0 and s["documents"] == 1 and idx.deleted == {(ds_def, "d1")}


def test_archived_purge_deletes_and_unbinds_named_rows(
    conn, archived_team
):  # the job runs as the owner
    t, ds_def, ds_n, ds_mem = archived_team
    idx = DatasetsStubIndex({ds_def: [_d("d1")], ds_n: [_d("d2")]})
    with as_owner(conn):
        s = retention.enforce_team_retention(conn, idx, team=t, actor="ops", dry_run=False)
        assert (
            s["datasets_deleted"] == 3 and _rows_for_workspace(conn, t) == 0
        )  # default, named, memory
        assert sorted(idx.deleted_datasets) == sorted([ds_def, ds_n, ds_mem])
        assert idx.on_purge_calls == [t]


def test_archived_purge_keeps_rows_when_a_delete_fails(conn, archived_team):
    t, ds_def, ds_n, _ = archived_team
    idx = DatasetsStubIndex({ds_def: [_d("d1")], ds_n: [_d("d2")]})
    idx.fail_datasets = {ds_n}
    with as_owner(conn):
        s = retention.enforce_team_retention(conn, idx, team=t, actor="ops", dry_run=False)
        assert s["datasets_deleted"] == 2 and idx.on_purge_calls == []
        assert (
            scope_datasets.get_workspace_dataset(conn, t, ds_n) is not None
            and _rows_for_workspace(conn, t) == 1
        )
