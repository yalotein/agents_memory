"""Multi-dataset helpers over ``scope_datasets`` (0017) on the real QA database."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import owner_seed, requires_db

from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.errors import MemoryError, ValidationError

# SQL-only helpers, run as the owner; the policy on scope_datasets is test_rls_isolation.py / test_rls_paths.py.
pytestmark = [requires_db, pytest.mark.usefixtures("conn_as_owner")]

T = "team_" + "b" * 32
OTHER = "team_" + "c" * 32


@owner_seed
def _seed(conn):
    sd.bind_dataset(conn, T, "ds-def")
    sd.bind_dataset(conn, T, "ds-mem", purpose="memory")
    assert sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000bb", dataset_id="ds-b", name="beta", created_by="u"
    )
    assert sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000aa", dataset_id="ds-a", name="Alpha", created_by="u"
    )


@owner_seed
def _annotation(conn, tenant, dataset_id, document_id):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.document_annotations"
            " (annotation_id, tenant, author_user_id, dataset_id, document_id, body, visibility)"
            " VALUES (:i, :t, 'u', :d, :doc, 'note', 'team')"
        ),
        {"i": uuid.uuid4(), "t": tenant, "d": dataset_id, "doc": document_id},
    )


@owner_seed
def _annotation_datasets(conn, tenant):
    return set(
        conn.execute(
            sa.text("SELECT dataset_id FROM agents_memory.document_annotations WHERE tenant = :t"),
            {"t": tenant},
        ).scalars()
    )


def test_named_scope_id():
    assert sd.named_scope_id(T, "0123456789ab") == f"{T}::ds::0123456789ab"
    for ws, key in (("", "0123456789ab"), (T, "0123456789AB"), (T, "abc")):
        with pytest.raises(ValidationError):
            sd.named_scope_id(ws, key)


def test_list_default_first_then_name_memory_hidden(conn):
    _seed(conn)
    rows = sd.list_workspace_datasets(conn, [T])
    assert [r["dataset_id"] for r in rows] == ["ds-def", "ds-a", "ds-b"]
    assert rows[0]["is_default"] and rows[1]["scope_id"] == f"{T}::ds::0000000000aa"
    assert set(rows[0]) == {
        "workspace_id",
        "scope_id",
        "dataset_id",
        "name",
        "is_default",
        "created_by",
        "created_at",
    }


def test_insert_conflicts_return_false(conn):
    _seed(conn)
    assert not sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000cc", dataset_id="ds-c", name="ALPHA", created_by="u"
    )
    assert not sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000cc", dataset_id="ds-a", name="gamma", created_by="u"
    )
    assert not sd.insert_workspace_dataset(
        conn, workspace_id=T, key="0000000000aa", dataset_id="ds-c", name="gamma", created_by="u"
    )


def test_count_includes_default(conn):
    _seed(conn)
    assert sd.count_workspace_datasets(conn, T) == 3


def test_rename_clash_is_conflict(conn):
    _seed(conn)
    with pytest.raises(MemoryError) as e:
        sd.rename_workspace_dataset(conn, workspace_id=T, dataset_id="ds-b", name="ALPHA")
    assert e.value.code == "CONFLICT" and e.value.detail.details["dataset_id"] == "ds-a"
    # The savepoint keeps the caller's transaction usable.
    assert sd.get_workspace_dataset(conn, T, "ds-b")["name"] == "beta"


def test_rename_missing_is_not_found(conn):
    _seed(conn)
    with pytest.raises(MemoryError) as e:
        sd.rename_workspace_dataset(conn, workspace_id=OTHER, dataset_id="ds-b", name="x")
    assert e.value.code == "NOT_FOUND" and e.value.detail.details == {"object": "dataset"}


def test_default_can_be_renamed(conn):
    _seed(conn)
    row = sd.rename_workspace_dataset(conn, workspace_id=T, dataset_id="ds-def", name="General")
    assert row["name"] == "General" and row["is_default"] is True


def test_delete_default_refused(conn):
    _seed(conn)
    with pytest.raises(MemoryError) as e:
        sd.delete_workspace_dataset(conn, workspace_id=T, dataset_id="ds-def")
    assert e.value.code == "CONFLICT" and e.value.detail.details["reason"] == "default_dataset"


def test_delete_missing_is_not_found(conn):
    _seed(conn)
    with pytest.raises(MemoryError) as e:
        sd.delete_workspace_dataset(conn, workspace_id=T, dataset_id="ds-mem")
    assert e.value.code == "NOT_FOUND" and e.value.detail.details["object"] == "dataset"


def test_delete_removes_only_that_datasets_annotations(conn):
    _seed(conn)
    _annotation(conn, T, "ds-a", "d1")
    _annotation(conn, T, "ds-b", "d2")
    _annotation(conn, T, "ds-def", "d3")
    assert sd.delete_workspace_dataset(conn, workspace_id=T, dataset_id="ds-a") == 1
    assert _annotation_datasets(conn, T) == {"ds-b", "ds-def"}
    assert sd.get_workspace_dataset(conn, T, "ds-a") is None


def test_foreign_workspace_row_is_invisible(conn):
    _seed(conn)
    assert sd.get_workspace_dataset(conn, OTHER, "ds-a") is None
    assert sd.get_workspace_dataset(conn, T, "ds-mem") is None


def test_repo_wrappers(repo, conn):
    _seed(conn)
    assert [r["dataset_id"] for r in repo.workspace_datasets([T, OTHER])] == [
        "ds-def",
        "ds-a",
        "ds-b",
    ]
    assert repo.workspace_dataset(T, "ds-a")["name"] == "Alpha"
    assert repo.workspace_dataset(OTHER, "ds-a") is None
