"""``am`` control plane and RPC data plane against the real app (P4-8).

``remote.http_client`` is the test seam: it returns ``TestClient(create_app())``
over the QA Postgres, so every command runs the real ``/am/v1`` routes with a
native account's personal key from ``AGENTS_MEMORY_API_KEY``.
"""

from __future__ import annotations

import io
import json
import sys
import uuid
from types import SimpleNamespace

import _teams_api_support
import pytest
import sqlalchemy as sa
from _teams_api_support import requires_db
from fastapi.testclient import TestClient

from agents_memory.memory import keymint
from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.cli import main, remote
from agents_memory.platform import app as app_module

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


@pytest.fixture
def cli_as(world, v1_app, tmp_path, monkeypatch):
    """Point the CLI at the app and return ``login(label) -> account`` that sets the env key."""
    for name in ("AM_PROFILE", "AM_WORKSPACE", "AGENTS_MEMORY_WORKSPACE_ID", "AM_LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # `auth login` saves a profile under ~/.config
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))
    client = TestClient(v1_app)
    monkeypatch.setattr(remote, "http_client", lambda: client)

    def login(label: str):
        acct = world.account(label)
        with world.engine.begin() as conn:
            key, _ = keymint.mint_key(
                conn, sub=acct.user_id, tenant=acct.user_id, user=acct.user_id
            )
        monkeypatch.setenv("AGENTS_MEMORY_API_KEY", key)
        return acct

    return login


def _json(capsys, argv: list[str]) -> dict:
    capsys.readouterr()  # drop output of earlier commands
    assert main(["--json", *argv]) == 0, capsys.readouterr().err
    return json.loads(capsys.readouterr().out)


@requires_db
def test_team_lifecycle_over_v1(cli_as, world, capsys):
    other = world.client("cli-member")
    me = cli_as("cli-owner")
    assert _json(capsys, ["auth", "whoami"])["user_id"] == me.user_id
    team = _json(capsys, ["teams", "create", "CLI Team"])["team_id"]
    world.teams.append(team)
    assert [t["team_id"] for t in _json(capsys, ["teams", "list"])["teams"]] == [team]
    assert _json(capsys, ["teams", "show", team])["role"] == "owner"
    added = _json(
        capsys, ["teams", "members", "add", team, other.email]
    )  # existing account: invited
    assert added["user_id"] == other.user_id
    assert other.post(f"/am/v1/invites/{added['invite_id']}/accept").status_code == 200
    assert {m["user_id"] for m in _json(capsys, ["teams", "members", "list", team])["members"]} == {
        me.user_id,
        other.user_id,
    }
    assert (
        _json(capsys, ["teams", "members", "role", team, other.user_id, "owner"])["role"] == "owner"
    )
    assert _json(capsys, ["teams", "retention", "set", team, "30", "--document-days", "7"]) == {
        "team_id": team,
        "retention_days": 30,
        "document_retention_days": 7,
    }
    assert _json(capsys, ["teams", "retention", "show", team])["retention_days"] == 30
    assert _json(capsys, ["teams", "retention", "run", team, "--dry-run"])["dry_run"] is True
    assert _json(capsys, ["--yes", "teams", "members", "remove", team, other.user_id]) == {
        "ok": True
    }
    assert main(["--yes", "teams", "leave", team]) == 7  # LAST_OWNER
    assert "[LAST_OWNER]" in capsys.readouterr().err
    assert main(["--yes", "teams", "delete", team]) == 0
    assert main(["teams", "show", team]) == 6  # archived: WORKSPACE_NOT_AVAILABLE


@requires_db
def test_invites_over_v1(cli_as, world, capsys):
    invitee = world.account("cli-invitee")
    cli_as("cli-inviter")
    team = _json(capsys, ["teams", "create", "Invite Team"])["team_id"]
    world.teams.append(team)
    invite = _json(capsys, ["teams", "invites", "create", team, invitee.user_id])
    assert invite["user_id"] == invitee.user_id and invite["role"] == "member"
    assert [
        i["invite_id"] for i in _json(capsys, ["teams", "invites", "list", team])["invites"]
    ] == [invite["invite_id"]]
    assert main(["teams", "invites", "revoke", team, invite["invite_id"]]) == 0


@requires_db
def test_keys_and_workspaces_over_v1(cli_as, world, capsys, monkeypatch):
    me = cli_as("cli-keys")
    assert (
        main(["--json", "keys", "create", "--label", "p4-8"]) == 5
    )  # a key cannot mint keys (MSEC-07)
    assert "SESSION_REQUIRED" in capsys.readouterr().err
    password = lambda: monkeypatch.setattr("sys.stdin", io.StringIO(f"{_teams_api_support.PW}\n"))
    password()
    _json(
        capsys, ["auth", "login", "--email", me.email]
    )  # saves a session; every mint asks the password again
    password()
    made = _json(capsys, ["keys", "create", "--label", "p4-8", "--expires-days", "30"])
    assert made["api_key"].startswith("sk_am_") and made["label"] == "p4-8" and made["expires_at"]
    password()
    rotated = _json(capsys, ["keys", "rotate", made["key_id"]])
    listed = {k["key_id"] for k in _json(capsys, ["keys", "list"])["keys"]}
    assert rotated["key_id"] in listed and made["key_id"] not in listed
    assert _json(capsys, ["--yes", "keys", "revoke", rotated["key_id"]]) == {
        "revoked": [rotated["key_id"]]
    }
    directory = _json(capsys, ["workspaces", "list"])
    assert set(directory) == {
        "current_workspace_id",
        "workspaces",
    }  # the contract shape, not a bare list
    spaces = directory["workspaces"]
    assert [w["workspace_id"] for w in spaces if w["kind"] == "personal"] == [me.user_id]
    assert main(["workspaces", "use", "team_" + "f" * 32]) == 6


@requires_db
def test_data_plane_rpc_round_trip(cli_as, capsys):
    me = cli_as("cli-rpc")
    inv = _json(capsys, ["investigations", "start", "--title", "RPC"])["investigation_id"]
    assert _json(
        capsys, ["ruled-out", "add", inv, "--direction", "prior art X", "--reason", "too late"]
    )
    rows = _json(capsys, ["ruled-out", "list", inv])["ruled_out"]
    assert [r["direction"] for r in rows] == ["prior art X"]
    listed = _json(capsys, ["--workspace", "personal", "investigations", "list"])
    assert listed["workspace_id"] == me.user_id and inv in {
        i["id"] for i in listed["investigations"]
    }
    assert main(["investigations", "recall", "not-a-uuid"]) == 3
    assert "[VALIDATION_ERROR]" in capsys.readouterr().err


@requires_db
def test_unknown_key_is_exit5(cli_as, monkeypatch, capsys):
    cli_as("cli-bad")
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "sk_am_not_a_real_key")
    assert main(["teams", "list"]) == 5
    assert "[UNAUTHORIZED]" in capsys.readouterr().err


# --- datasets (P11-6) ---------------------------------------------------------------------------------


class _FakeIndex:
    """RAGFlow stand-in for the dataset routes: unique ids, every delete succeeds."""

    def for_scope(self, scope_id, *, write):
        return self

    def ensure_dataset(self, ws):
        return "ds-default"

    def create_documents_dataset(self, ws, key):
        return f"ds-cli-{uuid.uuid4().hex[:16]}"

    def delete_named_dataset(self, ws, dataset_id, *, created_key=None):
        return True


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def ds_team(cli_as, world, monkeypatch):
    """``(team_id, owner, member)``: the CLI acts as the owner; the team's default dataset is bound."""
    monkeypatch.setattr(
        app_module, "RagflowIndex", SimpleNamespace(from_env=lambda **_kw: _FakeIndex())
    )
    member = world.account("ds-cli-member")
    owner = cli_as("ds-cli-owner")
    team = world.team(owner, name="CLI Datasets", members=(member,))
    with world.engine.begin() as conn:
        sd.bind_dataset(conn, team, f"ds-def-{uuid.uuid4().hex[:12]}")
    yield team, owner, member
    with world.engine.begin() as conn:
        conn.execute(
            sa.text("DELETE FROM agents_memory.scope_datasets WHERE workspace_id = :w"), {"w": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.investigation_events WHERE tenant = :w"), {"w": team}
        )


@requires_db
def test_datasets_create_list_rename_delete(ds_team, capsys, monkeypatch):
    team, _, _ = ds_team
    ds = _json(capsys, ["--workspace", team, "datasets", "create", "Contracts"])["dataset_id"]
    capsys.readouterr()
    assert main(["--lang", "zh", "--workspace", team, "datasets", "list"]) == 0
    out = capsys.readouterr().out
    assert "通用" in out and "Contracts" in out and "名称" in out
    assert out.index("通用") < out.index("Contracts")  # the default row first
    assert main(["--workspace", team, "datasets", "rename", ds, "Deals"]) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a terminal
    capsys.readouterr()
    assert main(["--workspace", team, "datasets", "delete", ds]) == 3
    assert "CONFIRMATION_REQUIRED" in capsys.readouterr().err
    assert main(["--workspace", team, "--yes", "datasets", "delete", ds]) == 0
    assert ds not in {
        d["dataset_id"]
        for d in _json(capsys, ["--workspace", team, "datasets", "list"])["datasets"]
    }


@requires_db
def test_datasets_delete_typed_name_on_tty(ds_team, capsys, monkeypatch):
    team, _, _ = ds_team
    ds = _json(capsys, ["--workspace", team, "datasets", "create", "Deals"])["dataset_id"]
    monkeypatch.setattr(sys, "stdin", _Tty("x\n"))
    assert main(["--workspace", team, "datasets", "delete", ds]) == 3
    monkeypatch.setattr(sys, "stdin", _Tty("Deals\n"))
    capsys.readouterr()
    assert main(["--workspace", team, "datasets", "delete", ds]) == 0
    assert "Deals" in capsys.readouterr().err  # the impact line names the dataset


@requires_db
def test_member_create_exits_5(ds_team, world, capsys, monkeypatch):
    team, _, member = ds_team
    with world.engine.begin() as conn:
        key, _ = keymint.mint_key(
            conn, sub=member.user_id, tenant=member.user_id, user=member.user_id
        )
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", key)
    assert main(["--workspace", team, "datasets", "create", "Nope"]) == 5
    assert "[OWNER_REQUIRED]" in capsys.readouterr().err


@requires_db
def test_limit_exits_7(ds_team, world, capsys):
    team, owner, _ = ds_team
    with world.engine.begin() as conn:
        for i in range(19):  # default + 19 named = 20
            key = uuid.uuid4().hex[:12]
            sd.insert_workspace_dataset(
                conn,
                workspace_id=team,
                key=key,
                dataset_id=f"ds-seed-{key}",
                name=f"seed {i}",
                created_by=owner.user_id,
            )
    assert main(["--workspace", team, "datasets", "create", "Twenty-one"]) == 7
    assert "[DATASET_LIMIT_REACHED]" in capsys.readouterr().err
