"""``am`` profiles, workspace fallbacks and the credential chain (P4-9); no network, no DB."""

from __future__ import annotations

import io
import json
import os
import stat
from argparse import Namespace

import httpx
import pytest

from agents_memory.memory.cli import main, remote
from agents_memory.memory.cli.auth import (
    Profile,
    _save_store,
    load_profile,
    resolve_credential,
    resolve_profile_and_workspace,
    save_profile,
)

ENV_NAMES = (
    "AGENTS_MEMORY_API_KEY",
    "AGENTS_MEMORY_KEY_ALIAS",
    "AGENTS_MEMORY_KEYRING",
    "AGENTS_MEMORY_ORCHESTRATOR_URL",
    "AM_PROFILE",
    "AM_WORKSPACE",
    "AGENTS_MEMORY_WORKSPACE_ID",
)


@pytest.fixture(autouse=True)
def tmp_config(tmp_path, monkeypatch):
    """A private HOME (config.toml) and credentials file; no ambient key or profile."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(remote.CREDENTIALS_PATH_ENV, str(tmp_path / "credentials.json"))
    return tmp_path


@pytest.fixture
def bearer_seen(monkeypatch):
    """The platform answers 401 to everything and records each Authorization header."""
    seen: list[str | None] = []

    def answer(request):
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED"}})

    monkeypatch.setattr(
        remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    return seen


def _args(stdin: str | None) -> Namespace:
    """Parsed global flags; ``stdin`` set means ``--api-key-stdin`` (the test feeds ``sys.stdin``)."""
    return Namespace(api_key_stdin=stdin is not None, profile=None, workspace=None)


def _env(env_key: str | None, alias: str | None, ring=None) -> dict:
    env = {}
    if env_key:
        env["AGENTS_MEMORY_API_KEY"] = env_key
    if alias:
        env["AGENTS_MEMORY_KEY_ALIAS"] = alias
        env["AGENTS_MEMORY_KEYRING"] = str(ring)
    return env


def _ring(tmp_path, keys: dict) -> object:
    path = tmp_path / "ring.json"
    path.write_text(json.dumps(keys))
    path.chmod(0o600)
    return path


def _profile(profile_key: str | None, session: str | None) -> Profile:
    saved = {}
    if profile_key:
        saved["api_key"] = profile_key
    if session:
        saved.update(session=session, session_expires_at="2999-01-01T00:00:00+00:00")
    _save_store({"default": saved})
    return load_profile("default")


@pytest.mark.parametrize(
    "stdin,env,alias,profile_key,session,want",
    [
        ("sk_am_s", "sk_am_e", None, "sk_am_p", "ams_s", "stdin"),
        (None, "sk_am_e", None, "sk_am_p", "ams_s", "env"),
        (None, None, "alice", "sk_am_p", "ams_s", "keyring"),
        (None, None, None, "sk_am_p", "ams_s", "profile_key"),
        (None, None, None, None, "ams_s", "profile_session"),
    ],
)
def test_precedence(tmp_config, monkeypatch, stdin, env, alias, profile_key, session, want):
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{stdin}\n" if stdin else ""))
    ring = _ring(tmp_config, {"alice": "sk_am_a"})
    cred = resolve_credential(_args(stdin), _env(env, alias, ring), _profile(profile_key, session))
    assert cred.source == want
    assert (
        cred.secret
        == {
            "stdin": "sk_am_s",
            "env": "sk_am_e",
            "keyring": "sk_am_a",
            "profile_key": "sk_am_p",
            "profile_session": "ams_s",
        }[want]
    )


def test_expired_session_is_no_credential(tmp_config):
    _save_store(
        {"default": {"session": "ams_old", "session_expires_at": "2000-01-01T00:00:00+00:00"}}
    )
    assert resolve_credential(_args(None), {}, load_profile("default")) is None


def test_profile_and_workspace_fallbacks(tmp_config, capsys):
    p, ws = resolve_profile_and_workspace(
        _args(None), {"AM_PROFILE": "local", "AM_WORKSPACE": "team_x"}
    )
    assert (p.name, p.mode, ws) == ("local", "local", "team_x")
    p, ws = resolve_profile_and_workspace(_args(None), {})
    assert (p.name, p.mode, ws, p.url) == ("default", "api", "personal", "http://127.0.0.1:8009")
    save_profile(Profile("default", "api", "http://h:1", "team_saved", None))
    assert resolve_profile_and_workspace(_args(None), {})[1] == "team_saved"
    assert resolve_profile_and_workspace(_args(None), {"AM_WORKSPACE": "team_env"})[1] == "team_env"
    both = {
        "AGENTS_MEMORY_WORKSPACE_ID": "team_doc",
        "AM_WORKSPACE": "team_env",
    }  # MIFC-10: the Skill's name wins
    assert resolve_profile_and_workspace(_args(None), both)[1] == "team_doc"
    assert (
        "AM_WORKSPACE (team_env) differ; using team_doc" in capsys.readouterr().err
    )  # no silent switch
    resolve_profile_and_workspace(_args(None), {**both, "AM_WORKSPACE": "team_doc"})
    assert capsys.readouterr().err == ""


def test_save_profile_keeps_other_profiles_and_no_secrets(tmp_config):
    save_profile(Profile("ops", "local", "http://x:9", None, "ops-retention"))
    path = save_profile(Profile("default", "api", "http://h:1", 'we"ird', None))
    assert load_profile("ops") == Profile("ops", "local", "http://x:9", None, "ops-retention")
    assert load_profile("default").workspace == 'we"ird'
    assert "sk_am_" not in path.read_text() and "ams_" not in path.read_text()


def test_credentials_file_is_0600(tmp_config):
    _profile("sk_am_p", None)
    assert stat.S_IMODE(os.stat(tmp_config / "credentials.json").st_mode) == 0o600


def test_legacy_flat_credentials_become_the_default_profile(tmp_config):
    (tmp_config / "credentials.json").write_text(
        json.dumps({"api_key": "sk_am_old", "key_id": "k1", "access_token": "jwt"})
    )
    cred = resolve_credential(_args(None), {}, load_profile("default"))
    assert (cred.source, cred.secret) == ("profile_key", "sk_am_old")


def test_demo_key_ignored(tmp_config, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_DEMO_KEY", "sk_am_demo")
    assert resolve_credential(_args(None), os.environ, load_profile("default")) is None


def test_api_key_stdin_reads_first_line(monkeypatch, bearer_seen):
    monkeypatch.setattr("sys.stdin", io.StringIO("sk_am_piped\nrest\n"))
    assert main(["--api-key-stdin", "teams", "list"]) == 5
    assert bearer_seen == ["Bearer sk_am_piped"]


def test_as_only_in_local(capsys):
    assert main(["--profile", "default", "--as", "x", "teams", "list"]) == 2


def test_profile_url_reaches_the_command(monkeypatch):
    seen_urls: list[str] = []

    def answer(request):
        seen_urls.append(str(request.url))
        return httpx.Response(200, json={"user_id": "u"})

    monkeypatch.setattr(
        remote, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    save_profile(Profile("staging", "api", "http://staging.example:8009", None, None))
    assert main(["--profile", "staging", "auth", "whoami", "--json"]) == 0
    assert seen_urls == ["http://staging.example:8009/am/v1/me"]


def test_mcp_serve_gets_the_resolved_key(monkeypatch):  # MIFC-04
    from agents_memory.memory import server

    seen = []
    monkeypatch.setenv(
        "AGENTS_MEMORY_API_KEY", ""
    )  # empty counts as unset; teardown removes the key
    monkeypatch.setattr(
        server, "main", lambda: seen.append(os.environ.get("AGENTS_MEMORY_API_KEY"))
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("sk_am_piped\n"))
    assert main(["--api-key-stdin", "mcp", "serve"]) == 0
    assert seen == ["sk_am_piped"]
