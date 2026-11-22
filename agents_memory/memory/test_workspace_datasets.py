"""P11-3: owner-only dataset create, rename and delete on the real QA Postgres (rolled back).

RAGFlow is a recording fake index; the service runs its transactions as savepoints of the
fixture connection, so nothing is committed.
"""

from __future__ import annotations

import json
import re
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _repo_test_support import _seed_team, owner_seed, requires_db

from agents_memory.auth.apikey import Identity
from agents_memory.memory import scope_datasets as sd
from agents_memory.memory import workspace_datasets as wd
from agents_memory.memory.errors import MemoryError, MemoryErrorCode

pytestmark = requires_db


class _Hex12:
    def __eq__(self, other):
        return isinstance(other, str) and re.fullmatch(r"[0-9a-f]{12}", other) is not None


ANY_HEX12 = _Hex12()


class FakeIndex:
    """Records every RAGFlow call; ``for_scope`` returns itself."""

    def __init__(self):
        self.created, self.ensured, self.deleted, self.calls = [], [], [], []
        self.on_create = None
        self.preparing = False
        self.delete_result = True
        self.create_error = None

    def for_scope(self, scope_id, *, write):
        self.calls.append(("for_scope", scope_id, write))
        if self.preparing:
            raise MemoryError(code=MemoryErrorCode.WORKSPACE_PREPARING)
        return self

    def ensure_dataset(self, ws):
        self.ensured.append(ws)
        return "ds-def"

    def create_documents_dataset(self, ws, key):
        if self.create_error:
            raise self.create_error
        self.created.append((ws, key))
        if self.on_create:
            self.on_create()
        return f"ds-new-{len(self.created)}"

    def delete_named_dataset(self, ws, dataset_id, *, created_key=None):
        self.deleted.append((ws, dataset_id, created_key))
        return self.delete_result


@pytest.fixture
def fake_index():
    return FakeIndex()


def _ns(team_id, owner, member):
    return SimpleNamespace(
        id=team_id,
        owner=Identity(team_id, owner),
        member=Identity(team_id, member),
        outsider=Identity(team_id, "u-outsider"),
    )


@pytest.fixture
@owner_seed
def team(conn):
    owner, member = f"u-own-{uuid.uuid4().hex[:8]}", f"u-mem-{uuid.uuid4().hex[:8]}"
    team_id = _seed_team(conn, {owner: "owner", member: "member"})
    sd.bind_dataset(conn, team_id, f"ds-def-{team_id[-6:]}")
    return _ns(team_id, owner, member)


@pytest.fixture
@owner_seed
def other_team(conn):
    owner = f"u-own-{uuid.uuid4().hex[:8]}"
    team_id = _seed_team(conn, {owner: "owner"})
    sd.insert_workspace_dataset(
        conn,
        workspace_id=team_id,
        key="0000000000ff",
        dataset_id=f"ds-f-{team_id[-6:]}",
        name="Foreign",
        created_by=owner,
    )
    return SimpleNamespace(id=team_id, dataset_id=f"ds-f-{team_id[-6:]}")


@pytest.fixture
def personal():
    user = f"u-p-{uuid.uuid4().hex[:8]}"
    return Identity(user, user)


@owner_seed
def _events(conn, ws):
    return conn.execute(
        sa.text(
            "SELECT verb, payload FROM agents_memory.investigation_events WHERE tenant = :t ORDER BY id"
        ),
        {"t": ws},
    ).all()


def _verbs(conn, ws):
    return sorted(
        e.verb for e in _events(conn, ws)
    )  # one transaction: ids and created_at do not order


def _payloads(conn, ws):
    return [e.payload for e in _events(conn, ws)]


@owner_seed
def _seed_named(conn, ws, n):
    for _ in range(n):
        key = uuid.uuid4().hex[:12]
        assert sd.insert_workspace_dataset(
            conn,
            workspace_id=ws,
            key=key,
            dataset_id=f"ds-seed-{key}",
            name=f"seed {key}",
            created_by="u",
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


# Test-side reads and edits run as the owner: the code under test sets its own RLS context.
_count, _get = owner_seed(sd.count_workspace_datasets), owner_seed(sd.get_workspace_dataset)
_list, _bound = owner_seed(sd.list_workspace_datasets), owner_seed(sd.bound_dataset_id)


@owner_seed
def _sql(conn, statement, params):
    return conn.execute(sa.text(statement), params)


def _code(exc_info):
    return exc_info.value.code


def _details(exc_info):
    return exc_info.value.detail.details


def test_owner_creates_named_dataset(conn, team, fake_index):
    out = wd.create_dataset(conn, fake_index, team.owner, name=" Contracts ")
    assert out == {
        "workspace_id": team.id,
        "dataset_id": "ds-new-1",
        "name": "Contracts",
        "is_default": False,
    }
    assert fake_index.created == [(team.id, ANY_HEX12)] and fake_index.ensured == [team.id]
    assert _verbs(conn, team.id) == ["dataset_created"]
    assert "Contracts" not in json.dumps(_payloads(conn, team.id))
    assert [r["name"] for r in wd.list_datasets(conn, team.member)] == [None, "Contracts"]


def test_member_is_owner_required_and_ragflow_untouched(conn, team, fake_index):
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.member, name="x")
    assert _code(e) == "OWNER_REQUIRED" and fake_index.created == [] and fake_index.calls == []


def test_non_member_is_closed(conn, team, fake_index):
    for call in (
        lambda: wd.create_dataset(conn, fake_index, team.outsider, name="x"),
        lambda: wd.list_datasets(conn, team.outsider),
    ):
        with pytest.raises(MemoryError) as e:
            call()
        assert (
            _code(e) == "NOT_FOUND"
        )  # the RLS context gate refuses first (P12); HTTP answers WORKSPACE_NOT_AVAILABLE
    assert fake_index.calls == []


def test_archived_team_is_closed(conn, team, fake_index):
    _sql(
        conn, "UPDATE agents_memory.teams SET archived_at = now() WHERE tenant = :t", {"t": team.id}
    )
    with pytest.raises(MemoryError) as e:
        wd.list_datasets(conn, team.owner)
    assert _code(e) == "WORKSPACE_NOT_AVAILABLE"


def test_personal_workspace_owner_is_the_user(conn, personal, fake_index):
    out = wd.create_dataset(conn, fake_index, personal, name="Mine")
    assert out["workspace_id"] == personal.tenant and fake_index.ensured == [personal.tenant]
    assert [r["name"] for r in wd.list_datasets(conn, personal)] == ["Mine"]


@pytest.mark.parametrize("name", ["General", "general", "通用"])
def test_reserved_names_conflict_without_ragflow(conn, team, fake_index, name):
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name=name)
    assert (
        _code(e) == "CONFLICT"
        and _details(e)["reason"] == "reserved_name"
        and fake_index.created == []
    )


@pytest.mark.parametrize("name", ["", "   ", "a" * 65, "bad\x07name"])
def test_invalid_names(conn, team, fake_index, name):
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name=name)
    assert _code(e) == "VALIDATION_ERROR" and _details(e)["fields"][0]["field"] == "name"


def test_validate_name_nfc_and_display_name():
    assert wd.validate_name("　Café ") == "Café"
    assert wd.display_name({"name": None, "is_default": True}, "zh") == "通用"
    assert wd.display_name({"name": "X", "is_default": True}, "en") == "X"


def test_taken_name_conflicts_with_holder(conn, team, fake_index):
    held = wd.create_dataset(conn, fake_index, team.owner, name="Alpha")["dataset_id"]
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="ALPHA")
    assert (
        _code(e) == "CONFLICT"
        and _details(e)["dataset_id"] == held
        and len(fake_index.created) == 1
    )


def test_twenty_first_is_limit_reached(conn, team, fake_index):
    _seed_named(conn, team.id, 19)
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="Twenty-one")
    assert _code(e) == "DATASET_LIMIT_REACHED" and fake_index.created == []


def test_limit_rechecked_under_lock(conn, team, fake_index):
    _seed_named(conn, team.id, 18)  # default + 18 = 19: the pre-check passes
    fake_index.on_create = lambda: _seed_named(
        conn, team.id, 1
    )  # a concurrent insert lands before transaction 2
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="Twenty-one")
    assert _code(e) == "DATASET_LIMIT_REACHED" and fake_index.deleted == [
        (team.id, "ds-new-1", ANY_HEX12)
    ]
    assert fake_index.deleted[0][2] == fake_index.created[0][1]


def test_owner_demoted_mid_create_is_refused_and_cleaned(conn, team, fake_index):
    fake_index.on_create = lambda: _sql(
        conn,
        "UPDATE agents_memory.memberships SET role = 'member' WHERE tenant = :t AND user_id = :u",
        {"t": team.id, "u": team.owner.user},
    )
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="Late")
    assert _code(e) == "OWNER_REQUIRED" and fake_index.deleted == [(team.id, "ds-new-1", ANY_HEX12)]
    assert _count(conn, team.id) == 1 and _verbs(conn, team.id) == []


def test_create_ragflow_failure_is_unavailable(conn, team, fake_index):
    fake_index.create_error = RuntimeError("dataset_create_failed")
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="Down")
    assert _code(e) == "RAGFLOW_UNAVAILABLE" and _count(conn, team.id) == 1


def test_rename_is_postgres_only(conn, team, fake_index):
    ds = wd.create_dataset(conn, fake_index, team.owner, name="Old")["dataset_id"]
    fake_index.calls.clear()
    for name in ("New", "Newer"):
        out = wd.rename_dataset(conn, team.owner, ds, name=name)
    assert out["name"] == "Newer" and _get(conn, team.id, ds)["name"] == "Newer"
    assert fake_index.calls == []
    assert _verbs(conn, team.id) == [
        "dataset_created",
        "dataset_renamed",
        "dataset_renamed",
    ]  # sorted
    assert "New" not in json.dumps(_payloads(conn, team.id))
    with pytest.raises(MemoryError) as e:
        wd.rename_dataset(conn, team.member, ds, name="Nope")
    assert _code(e) == "OWNER_REQUIRED"


def test_delete_needs_matching_name_and_cleans_up(conn, team, fake_index):
    ds = wd.create_dataset(conn, fake_index, team.owner, name="Café")["dataset_id"]
    _annotation(conn, team.id, ds, "d1")
    with pytest.raises(MemoryError) as e:
        wd.delete_dataset(conn, fake_index, team.owner, ds, confirm_name="cafe")
    assert _code(e) == "VALIDATION_ERROR" and _details(e)["fields"][0]["field"] == "confirm_name"
    assert fake_index.deleted == []
    out = wd.delete_dataset(
        conn, fake_index, team.owner, ds, confirm_name="Café"
    )  # NFD input matches
    assert out == {"dataset_id": ds, "deleted": True, "annotations_deleted": 1}
    assert _get(conn, team.id, ds) is None
    assert fake_index.deleted == [(team.id, ds, None)]
    assert {e.verb: e.payload for e in _events(conn, team.id)}["dataset_deleted"] == {
        "dataset_id": ds,
        "annotations_deleted": 1,
    }


def test_delete_default_is_conflict(conn, team, fake_index):
    default = _bound(conn, team.id)
    with pytest.raises(MemoryError) as e:
        wd.delete_dataset(conn, fake_index, team.owner, default, confirm_name="General")
    assert (
        _code(e) == "CONFLICT"
        and _details(e)["reason"] == "default_dataset"
        and fake_index.calls == []
    )


def test_delete_foreign_id_is_not_found_without_ragflow(conn, team, other_team, fake_index):
    with pytest.raises(MemoryError) as e:
        wd.delete_dataset(
            conn, fake_index, team.owner, other_team.dataset_id, confirm_name="Foreign"
        )
    assert _code(e) == "NOT_FOUND" and _details(e)["object"] == "dataset" and fake_index.calls == []
    assert _get(conn, other_team.id, other_team.dataset_id) is not None


def test_ragflow_failure_changes_nothing(conn, team, fake_index):
    ds = wd.create_dataset(conn, fake_index, team.owner, name="Keep")["dataset_id"]
    _annotation(conn, team.id, ds, "d1")
    fake_index.delete_result = False
    with pytest.raises(MemoryError) as e:
        wd.delete_dataset(conn, fake_index, team.owner, ds, confirm_name="Keep")
    assert _code(e) == "RAGFLOW_UNAVAILABLE"
    assert _get(conn, team.id, ds) is not None
    assert (
        _sql(
            conn,
            "SELECT count(*) FROM agents_memory.document_annotations WHERE dataset_id = :d",
            {"d": ds},
        ).scalar_one()
        == 1
    )


def test_retry_after_crash_window_completes(conn, team, fake_index):
    # RAGFlow already deleted the dataset, the row survived; delete_named_dataset answers True.
    _seed_named(conn, team.id, 1)
    row = _list(conn, [team.id])[1]
    out = wd.delete_dataset(
        conn, fake_index, team.owner, row["dataset_id"], confirm_name=row["name"]
    )
    assert out["deleted"] is True and _count(conn, team.id) == 1


def test_preparing_tenant_is_503(conn, team, fake_index):
    fake_index.preparing = True
    with pytest.raises(MemoryError) as e:
        wd.create_dataset(conn, fake_index, team.owner, name="Soon")
    assert _code(e) == "WORKSPACE_PREPARING" and _count(conn, team.id) == 1
    assert _verbs(conn, team.id) == []
