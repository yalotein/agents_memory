"""One-shot move of legacy memory projections out of the document datasets (P3-3).

Seeded pre-0012 upgrade: no ``scope_datasets`` rows exist until the mover binds
them. Postgres is the real QA database (rolled-back ``conn`` fixture); RAGFlow
is a recording fake index object whose bindings go through the real
``scope_datasets`` SQL, so the squatted-name rule is the production one.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import _scope, owner_seed, requires_db

from agents_memory.memory import scope_datasets
from agents_memory.memory.move_projections import main, move_projections
from agents_memory.memory.repo import MemoryRepo

pytestmark = [
    requires_db,
    pytest.mark.usefixtures("conn_as_owner"),
]  # the mover runs over the owner DSN

TEAM = "team_" + uuid.uuid4().hex
TEAM2 = "team_" + uuid.uuid4().hex
TEAM3 = "team_" + uuid.uuid4().hex


def doc(document_id: str, name: str, meta: dict | None = None) -> dict:
    return {"document_id": document_id, "name": name, "meta_fields": meta or {}}


class FakeIndex:
    """Recording stand-in for ``RagflowIndex`` holding one legacy dataset's documents."""

    is_noop = False

    def __init__(self, conn, *, legacy=None, docs=(), blobs=None) -> None:
        self.conn = conn
        self.legacy = dict(legacy or {})
        self.docs = list(docs)
        self.blobs = dict(blobs or {})
        self.upserts: list[tuple] = []
        self.deleted: list[str] = []
        self.upsert_ok = True

    def find_dataset(self, scope: str, *, bind: bool = True) -> str | None:
        ds = scope_datasets.bound_dataset_id(self.conn, scope)
        legacy = self.legacy.get(scope)
        if ds or legacy is None or not bind:
            return ds or legacy
        scope_datasets.bind_dataset(self.conn, scope, legacy)
        return scope_datasets.bound_dataset_id(self.conn, scope)  # None when squatted

    def list_corpus_documents(self, scope: str, *, bind: bool = True) -> dict | None:
        ds = self.find_dataset(scope, bind=bind)
        if ds is None:
            return None
        return {"dataset_id": ds, "documents": [dict(d) for d in self.docs], "complete": True}

    def download_document(self, dataset_id: str, document_id: str) -> bytes | None:
        return self.blobs.get(document_id)

    def upsert_memory(self, tenant, event_id, text, meta_fields=None) -> bool:
        self.upserts.append((tenant, event_id, text, meta_fields))
        return self.upsert_ok

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        self.deleted.append(document_id)
        self.docs = [d for d in self.docs if d["document_id"] != document_id]
        return True


def _bound(conn, scope: str) -> str | None:
    return scope_datasets.bound_dataset_id(conn, scope)


@owner_seed
def _insert_annotation(conn, *, tenant: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.document_annotations"
            " (annotation_id, tenant, author_user_id, dataset_id, document_id, body, visibility)"
            " VALUES (:id, :t, 'u_mover', 'ds-gone', 'doc-gone', 'note', 'private')"
        ),
        {"id": str(uuid.uuid4()), "t": tenant},
    )


@pytest.fixture
def mem(conn):
    repo = MemoryRepo.bound(conn)
    scopes: dict[str, object] = {}

    def remember(tenant: str, text: str) -> str:
        scope = _scope(
            tenant, namespace="notes"
        )  # "investigation" is reserved for the investigation verbs
        row = repo.record_memory(scope, text)
        scopes[row["event_id"]] = (scope, row["memory_id"])
        return row["event_id"]

    def forget(event_id: str) -> None:
        scope, memory_id = scopes[event_id]
        repo.forget_memory(scope, memory_id)

    return remember, forget


@pytest.fixture
def seeded(conn, mem):
    remember, forget = mem
    e1 = remember(TEAM, "text-e1")
    e2 = remember(TEAM, "gone")
    forget(e2)
    index = FakeIndex(
        conn,
        legacy={TEAM: "ds-legacy"},
        docs=[
            doc("d-e1", f"{e1}.txt", meta={"wedge_tenant": TEAM, "event_id": e1}),
            doc("d-e2", f"{e2}.txt"),
            doc("d-user", "report.txt"),
            doc("d-rand", f"{uuid.uuid4()}.txt"),
        ],
        blobs={"d-e1": b"text-e1"},
    )
    return index, e1


def test_apply_moves_live_deletes_stale_keeps_user_files(conn, seeded):
    index, e1 = seeded
    s = move_projections(conn, index, apply=True)
    assert index.upserts == [(TEAM, e1, "text-e1", {"wedge_tenant": TEAM, "event_id": e1})]
    assert set(index.deleted) == {"d-e1", "d-e2"}
    assert (s["moved"], s["deleted_stale"], s["failures"]) == (1, 1, 0)
    assert _bound(conn, TEAM) == "ds-legacy"  # apply binds
    again = move_projections(conn, index, apply=True)
    assert (again["moved"], again["deleted_stale"], again["failures"]) == (0, 0, 0)


def test_dry_run_writes_nothing(conn, seeded):
    index, _ = seeded
    s = move_projections(conn, index, apply=False)
    assert (s["moved"], s["deleted_stale"]) == (1, 1)
    assert index.upserts == [] and index.deleted == [] and _bound(conn, TEAM) is None


def test_upsert_failure_keeps_document_copy(conn, seeded, monkeypatch, capsys):
    index, _ = seeded
    index.upsert_ok = False
    s = move_projections(conn, index, apply=True)
    assert "d-e1" not in index.deleted and s["failures"] == 1 and s["moved"] == 0
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    assert main(["--apply"]) == 1
    assert "RAGFLOW_API_KEY is not set" in capsys.readouterr().err


def test_reports_annotations_without_legacy_dataset(conn):
    _insert_annotation(conn, tenant=TEAM2)  # TEAM2 has no dataset
    s = move_projections(conn, FakeIndex(conn), apply=False)
    assert TEAM2 in s["unbound_with_annotations"]


def test_squatted_legacy_name_is_not_bound_on_upgrade(conn, mem):
    remember, _ = mem
    scope_datasets.bind_dataset(conn, TEAM, "ds-legacy")  # TEAM already resolved
    e3 = remember(TEAM3, "text-e3")
    index = FakeIndex(
        conn,
        legacy={TEAM3: "ds-legacy"},
        docs=[doc("d-e3", f"{e3}.txt")],
        blobs={"d-e3": b"text-e3"},
    )
    s = move_projections(conn, index, apply=True)
    assert _bound(conn, TEAM3) is None and _bound(conn, TEAM) == "ds-legacy"
    assert index.upserts == [] and index.deleted == [] and s["moved"] == 0
