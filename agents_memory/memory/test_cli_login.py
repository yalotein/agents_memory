"""``am auth login``, ``auth logout``, ``workspaces use`` and plaintext-key output (P4-9).

The DB tests run the real ``/am/v1`` routes: ``remote.http_client`` returns
``TestClient(create_app())`` over the QA Postgres and accounts come from
``accounts.create_account``.
"""

from __future__ import annotations

import io
import json
import os
import re
import stat
from types import SimpleNamespace

import _teams_api_support
import httpx
import pytest
import sqlalchemy as sa
from _teams_api_support import PW, requires_db
from fastapi.testclient import TestClient

from agents_memory.memory.cli import main, remote
from agents_memory.memory.cli.auth import load_profile

engine = _teams_api_support.engine
v1_app = _teams_api_support.v1_app
world = _teams_api_support.world


@pytest.fixture(autouse=True)
def tmp_config(tmp_path, monkeypatch):
    for name in (
        "AGENTS_MEMORY_API_KEY",
        "AGENTS_MEMORY_KEY_ALIAS",
        "AM_PROFILE",
        "AM_WORKSPACE",
        "AGENTS_MEMORY_WORKSPACE_ID",
        "AM_LANG",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))
    return tmp_path


@pytest.fixture
def stdin(monkeypatch):
    """``stdin("pw\\n")`` feeds the next command's stdin (not a TTY: the password is the first line)."""
    return lambda text: monkeypatch.setattr("sys.stdin", io.StringIO(text))


@pytest.fixture
def cli_platform(world, v1_app, monkeypatch):
    client = TestClient(v1_app)
    monkeypatch.setattr(remote, "http_client", lambda: client)

    def key_count(email: str) -> int:
        with world.engine.connect() as conn:
            return conn.execute(
                sa.text(
                    "SELECT count(*) FROM agents_memory.api_keys k JOIN agents_memory.accounts a "
                    "ON a.user_id = k.sub WHERE a.email = :e AND k.status = 'active'"
                ),
                {"e": email},
            ).scalar_one()

    return SimpleNamespace(account=world.account, key_count=key_count, world=world)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(request):
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    monkeypatch.setattr(
        remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(refuse))
    )


def _saved(tmp_config) -> dict:
    return json.loads((tmp_config / "credentials.json").read_text())


@requires_db
def test_login_prints_key_id_not_secret_and_reuses(cli_platform, stdin, capsys, tmp_config):
    email = cli_platform.account("cli-login").email
    stdin(f"{PW}\n")
    assert main(["auth", "login", "--email", email]) == 0
    out = capsys.readouterr().out
    assert "sk_am_" not in out and "ams_" not in out
    key_id = re.search(r"Access key ([0-9a-f-]{36}) saved to profile default\.", out).group(1)
    assert out.startswith(f"Signed in as {email}.")
    keys_before = cli_platform.key_count(email)
    stdin(f"{PW}\n")
    assert main(["auth", "login", "--email", email]) == 0
    assert key_id in capsys.readouterr().out
    assert cli_platform.key_count(email) == keys_before == 1
    saved = _saved(tmp_config)["default"]
    assert (
        saved["key_id"] == key_id
        and saved["api_key"].startswith("sk_am_")
        and saved["session"].startswith("ams_")
    )
    assert stat.S_IMODE(os.stat(tmp_config / "credentials.json").st_mode) == 0o600
    assert "sk_am_" not in (tmp_config / ".config/agents_memory/config.toml").read_text()
    # The saved key now drives every command with no flag or env.
    assert main(["--json", "auth", "whoami"]) == 0
    assert json.loads(capsys.readouterr().out)["email"] == email


@requires_db
def test_login_mints_a_new_key_when_the_saved_one_is_revoked(
    cli_platform, stdin, capsys, tmp_config
):
    email = cli_platform.account("cli-relogin").email
    stdin(f"{PW}\n")
    assert main(["--json", "auth", "login", "--email", email]) == 0
    first = json.loads(capsys.readouterr().out)["key_id"]
    assert main(["--yes", "keys", "revoke", first]) == 0
    capsys.readouterr()
    stdin(f"{PW}\n")
    assert main(["--json", "auth", "login", "--email", email]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["key_id"] != first and second["reused"] is False and "api_key" not in second


@requires_db
def test_login_wrong_password_is_unauthorized(cli_platform, stdin, capsys, tmp_config):
    email = cli_platform.account("cli-badpw").email
    stdin("wrong-password\n")
    assert main(["--json", "auth", "login", "--email", email]) == 5
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "INVALID_CREDENTIALS"
    assert not (tmp_config / "credentials.json").exists()


@requires_db
def test_logout_revokes_the_key_and_clears_the_profile(cli_platform, stdin, capsys, tmp_config):
    email = cli_platform.account("cli-logout").email
    stdin(f"{PW}\n")
    assert main(["auth", "login", "--email", email, "--profile", "work"]) == 0
    assert load_profile("work").mode == "api" and "work" in _saved(tmp_config)
    assert main(["--profile", "work", "auth", "logout", "--yes"]) == 0
    assert cli_platform.key_count(email) == 0
    assert not (tmp_config / "credentials.json").exists()


@requires_db
def test_logout_keep_key_leaves_the_key_valid(cli_platform, stdin, tmp_config):
    email = cli_platform.account("cli-keep").email
    stdin(f"{PW}\n")
    assert main(["auth", "login", "--email", email]) == 0
    assert main(["auth", "logout", "--keep-key", "--yes"]) == 0
    assert cli_platform.key_count(email) == 1


@requires_db
def test_workspaces_use_saves_the_profile_workspace(cli_platform, stdin, capsys, tmp_config):
    owner = cli_platform.account("cli-ws")
    team = cli_platform.world.team(owner, "WS Team")
    stdin(f"{PW}\n")
    assert main(["auth", "login", "--email", owner.email]) == 0
    assert main(["workspaces", "use", team]) == 0
    assert load_profile("default").workspace == team
    assert main(["workspaces", "use", "team_" + "f" * 32]) == 6
    assert load_profile("default").workspace == team


def test_logout_without_credentials_is_unauthorized(no_network, capsys):
    assert main(["--json", "auth", "logout", "--yes"]) == 5
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "UNAUTHORIZED"


def test_keys_create_non_tty_needs_json(no_network, capsys):
    assert main(["keys", "create", "--label", "ci"]) == 3
    assert "--json" in capsys.readouterr().err


def test_login_in_local_mode_is_a_usage_error(no_network):
    assert main(["--profile", "local", "auth", "login", "--email", "a@example.com"]) == 2


@requires_db
def test_login_records_the_platform_url_as_the_key_host(
    cli_platform, stdin, capsys, tmp_config, monkeypatch
):
    monkeypatch.setenv(remote.ORCHESTRATOR_URL_ENV, "http://platform.example:8009/")
    email = cli_platform.account("cli-host").email
    stdin(f"{PW}\n")
    assert main(["--json", "auth", "login", "--email", email]) == 0
    key_id = json.loads(capsys.readouterr().out)["key_id"]
    with cli_platform.world.engine.connect() as conn:
        host = conn.execute(
            sa.text("SELECT host FROM agents_memory.api_keys WHERE id = :i"), {"i": key_id}
        ).scalar_one()
    assert host == "http://platform.example:8009"
