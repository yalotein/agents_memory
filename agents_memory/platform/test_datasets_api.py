"""``/am/v1/workspaces/{workspace_id}/datasets``: list, create, rename, delete (P11-4).

Real QA Postgres; every caller is a native account presenting a key. RAGFlow is a recording
fake injected through ``app_module.RagflowIndex``.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import _teams_api_support
import pytest
import sqlalchemy as sa
from _teams_api_support import requires_db
from fastapi.testclient import TestClient

from agents_memory.memory import keymint
from agents_memory.memory import scope_datasets as sd
from agents_memory.platform import app as app_module

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


class FakeIndex:
    """Records RAGFlow calls; ``for_scope`` returns itself; dataset ids are unique per run."""

    def __init__(self):
        self.created, self.deleted = [], []

    def for_scope(self, scope_id, *, write):
        return self

    def ensure_dataset(self, ws):
        return "ds-default"

    def create_documents_dataset(self, ws, key):
        self.created.append((ws, key))
        return f"ds-api-{uuid.uuid4().hex[:16]}"

    def delete_named_dataset(self, ws, dataset_id, *, created_key=None):
        self.deleted.append((ws, dataset_id))
        return True


@pytest.fixture
def fake_index(monkeypatch):
    fake = FakeIndex()
    monkeypatch.setattr(app_module, "_shared_index", lambda: fake)
    return fake


def _fmt(subs):
    def fmt(path: str) -> str:
        for placeholder, value in subs.items():
            path = path.replace(placeholder, value)
        return path

    return fmt


def _cleanup(engine, workspaces):
    with engine.begin() as conn:
        conn.execute(
            sa.text("DELETE FROM agents_memory.scope_datasets WHERE workspace_id = ANY(:w)"),
            {"w": workspaces},
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.investigation_events WHERE tenant = ANY(:w)"),
            {"w": workspaces},
        )


@pytest.fixture
def team_api(world, fake_index):  # seeds and cleanup on world.engine (the owner, RLS)
    owner, member, outsider = (
        world.client("ds-owner"),
        world.client("ds-member"),
        world.client("ds-out"),
    )
    team = world.team(owner, name="Dataset Team", members=(member,))
    named = f"ds-named-{uuid.uuid4().hex[:12]}"
    with world.engine.begin() as conn:
        sd.bind_dataset(conn, team, f"ds-def-{uuid.uuid4().hex[:12]}")
        assert sd.insert_workspace_dataset(
            conn,
            workspace_id=team,
            key=uuid.uuid4().hex[:12],
            dataset_id=named,
            name="Named",
            created_by=owner.user_id,
        )
        pinned_key, _ = keymint.mint_key(
            conn, sub=member.user_id, tenant=team, user=member.user_id, tenant_origin="team"
        )
    pinned = TestClient(world.app, headers={"Authorization": f"Bearer {pinned_key}"})
    yield SimpleNamespace(
        owner=owner,
        member=member,
        outsider=outsider,
        pinned=pinned,
        team_id=team,
        named=named,
        fmt=_fmt({"{t}": team, "{ds}": named}),
        index=fake_index,
    )
    _cleanup(world.engine, [team])


@pytest.fixture
def personal_api(world, fake_index):
    client = world.client("ds-personal")
    yield client
    _cleanup(world.engine, [client.user_id])


@requires_db
def test_owner_lifecycle(team_api):
    t = team_api
    r = t.owner.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "Contracts"})
    assert r.status_code == 201, r.text
    ds = r.json()["dataset_id"]
    assert r.json() == {
        "workspace_id": t.team_id,
        "dataset_id": ds,
        "name": "Contracts",
        "is_default": False,
    }
    assert r.headers["location"] == t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}")
    listed = t.member.get(t.fmt("/am/v1/workspaces/{t}/datasets")).json()
    assert listed["workspace_id"] == t.team_id
    assert [d["name"] for d in listed["datasets"]] == [
        None,
        "Contracts",
        "Named",
    ]  # default first, then by name
    r = t.owner.patch(t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"), json={"name": "Deals"})
    assert r.status_code == 200 and r.json() == {
        "workspace_id": t.team_id,
        "dataset_id": ds,
        "name": "Deals",
        "is_default": False,
    }
    r = t.owner.request(
        "DELETE", t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"), json={"confirm_name": "Deals"}
    )
    assert r.status_code == 204 and t.index.deleted == [(t.team_id, ds)]
    r = t.owner.patch(t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"), json={"name": "Gone"})
    assert r.status_code == 404 and r.json()["error"]["details"]["object"] == "dataset"


@requires_db
def test_write_requests_use_the_shared_index_and_build_none(team_api, monkeypatch):  # MCQ-07
    def build(**_kw):
        raise AssertionError("a request built its own RagflowIndex")

    monkeypatch.setattr(app_module, "RagflowIndex", SimpleNamespace(from_env=build))
    t = team_api
    r = t.owner.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "Shared"})
    assert r.status_code == 201, r.text
    ds = r.json()["dataset_id"]
    r = t.owner.request(
        "DELETE", t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{ds}"), json={"confirm_name": "Shared"}
    )
    assert r.status_code == 204 and t.index.deleted == [(t.team_id, ds)]


WRITES = [
    ("POST", "/am/v1/workspaces/{t}/datasets", {"name": "x"}),
    ("PATCH", "/am/v1/workspaces/{t}/datasets/{ds}", {"name": "y"}),
    ("DELETE", "/am/v1/workspaces/{t}/datasets/{ds}", {"confirm_name": "Named"}),
]


@requires_db
@pytest.mark.parametrize("method,path,body", WRITES)
def test_member_owner_required(team_api, method, path, body):
    r = team_api.member.request(method, team_api.fmt(path), json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "OWNER_REQUIRED"
    assert team_api.index.created == [] and team_api.index.deleted == []


@requires_db
@pytest.mark.parametrize(
    "method,path,body", WRITES + [("GET", "/am/v1/workspaces/{t}/datasets", None)]
)
def test_outsider_closed(team_api, method, path, body):
    r = team_api.outsider.request(method, team_api.fmt(path), json=body)
    assert r.status_code == 404 and r.json()["error"]["code"] == "WORKSPACE_NOT_AVAILABLE"


@requires_db
def test_pinned_key_reads_but_cannot_write(team_api):
    t = team_api
    r = t.pinned.get(t.fmt("/am/v1/workspaces/{t}/datasets"))
    assert r.status_code == 200 and len(r.json()["datasets"]) == 2
    r = t.pinned.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "x"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "PINNED_KEY_NOT_ALLOWED"


@requires_db
def test_reserved_name_and_limit(team_api, world):
    t = team_api
    r = t.owner.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "General"})
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "reserved_name"
    r = t.owner.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "named"})
    assert r.status_code == 409 and r.json()["error"]["details"]["dataset_id"] == t.named
    with world.engine.begin() as conn:
        for i in range(18):  # default + Named + 18 = 20
            key = uuid.uuid4().hex[:12]
            sd.insert_workspace_dataset(
                conn,
                workspace_id=t.team_id,
                key=key,
                dataset_id=f"ds-seed-{key}",
                name=f"seed {i}",
                created_by=t.owner.user_id,
            )
    r = t.owner.post(t.fmt("/am/v1/workspaces/{t}/datasets"), json={"name": "Twenty-one"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "DATASET_LIMIT_REACHED"
    assert t.index.created == []


@requires_db
def test_delete_default_and_wrong_confirm(team_api, world):
    t = team_api
    with world.engine.connect() as conn:
        default = sd.bound_dataset_id(conn, t.team_id)
    r = t.owner.request(
        "DELETE",
        t.fmt(f"/am/v1/workspaces/{{t}}/datasets/{default}"),
        json={"confirm_name": "General"},
    )
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "default_dataset"
    r = t.owner.request(
        "DELETE", t.fmt("/am/v1/workspaces/{t}/datasets/{ds}"), json={"confirm_name": "Other"}
    )
    assert (
        r.status_code == 400
        and r.json()["error"]["details"]["fields"][0]["field"] == "confirm_name"
    )
    assert t.index.deleted == []


@requires_db
def test_personal_alias(personal_api):
    r = personal_api.post("/am/v1/workspaces/personal/datasets", json={"name": "Mine"})
    assert r.status_code == 201 and r.json()["workspace_id"] == personal_api.user_id
    listed = personal_api.get("/am/v1/workspaces/personal/datasets").json()
    assert [d["name"] for d in listed["datasets"]] == ["Mine"]


@requires_db
def test_openapi_declares_credentials(team_api):
    paths = team_api.owner.get("/openapi.json").json()["paths"]
    collection = paths["/am/v1/workspaces/{workspace_id}/datasets"]
    item = paths["/am/v1/workspaces/{workspace_id}/datasets/{dataset_id}"]
    assert collection["get"]["x-am-credentials"] == ["personal", "pinned"]
    assert collection["post"]["x-am-credentials"] == ["personal"]
    assert item["patch"]["x-am-credentials"] == item["delete"]["x-am-credentials"] == ["personal"]
