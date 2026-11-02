"""Tests for the ``am`` auth CLI commands (Phase 4)."""

from __future__ import annotations

import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import httpx
import pytest

from extensions.memory import cli


def _fake_response(
    status_code: int = 200,
    body: Any = None,
) -> httpx.Response:
    """Build a real httpx.Response with the given status + JSON body."""
    if body is None:
        body = {}
    req = httpx.Request("GET", "http://test")
    return httpx.Response(status_code, json=body, request=req)


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture
def creds_path(tmp_path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Redirect the CLI's credentials file into a tmp path."""
    path = tmp_path / "credentials.json"
    monkeypatch.setenv(cli.CREDENTIALS_PATH_ENV, str(path))
    monkeypatch.setenv(cli.ORCHESTRATOR_URL_ENV, "http://test-orchestrator:8009")
    return str(path)


@pytest.fixture
def no_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the interactive prompt so tests don't block on stdin."""
    monkeypatch.setattr(cli, "getpass", Mock(getpass=Mock(return_value="hunter2")))
    monkeypatch.setattr("builtins.input", lambda *_: "user@example.com")


# --------------------------------------------------------------------------- #
# am login
# --------------------------------------------------------------------------- #


def test_login_writes_credentials_with_0600_perms(creds_path: str, no_prompt: None) -> None:
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-1",
                    "refresh_token": "REFRESH-1",
                    "expires_in": 3600,
                    "user": {"id": "sub-1", "email": "user@example.com"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_provisioned_plaintext",
                    "key_id": "key-id-1",
                    "tenant_id": "sub-1",
                    "user_id": "sub-1",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        code = cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    assert code == 0
    assert os.path.isfile(creds_path)

    # File mode is 0600 (owner read/write only).
    mode = stat.S_IMODE(os.stat(creds_path).st_mode)
    assert mode == stat.S_IRUSR | stat.S_IWUSR

    with open(creds_path) as f:
        body = json.load(f)
    assert body["access_token"] == "ACCESS-1"
    assert body["refresh_token"] == "REFRESH-1"
    assert body["api_key"] == "sk_am_provisioned_plaintext"
    assert body["key_id"] == "key-id-1"
    assert body["tenant_id"] == "sub-1"
    assert body["user_id"] == "sub-1"
    assert body["email"] == "user@example.com"
    assert body["orchestrator_url"] == "http://test-orchestrator:8009"

    # The exit criterion: no Supabase service URL or anon key in the
    # client-side credential file.
    with open(creds_path) as f:
        creds_text = f.read()
    assert "SUPABASE_URL" not in creds_text
    assert "SUPABASE_ANON_KEY" not in creds_text
    assert "anon" not in creds_text.lower()

    # Two POSTs: /login then /provision-key. Both hit the configured base.
    assert post.call_count == 2
    urls = [c.args[0] for c in post.call_args_list]
    assert urls == [
        "http://test-orchestrator:8009/login",
        "http://test-orchestrator:8009/provision-key",
    ]


def test_login_sends_bearer_from_session_to_provision(creds_path: str, no_prompt: None) -> None:
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-2",
                    "refresh_token": "REFRESH-2",
                    "user": {"id": "sub-2"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key2",
                    "key_id": "key-id-2",
                    "tenant_id": "sub-2",
                    "user_id": "sub-2",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    # The provision call carried the Bearer header from the login session.
    provision_call = post.call_args_list[1]
    headers = provision_call.kwargs.get("headers", {})
    assert headers.get("Authorization") == "Bearer ACCESS-2"


def test_login_with_host_provisions_once_and_never_revokes(
    creds_path: str, no_prompt: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`am login --host h` must provision exactly once (login + one provision).

    Regression for docs/issues/2026-09-29-cli-login-double-provision.md: the
    old flow re-provisioned a second key just to attach the host label and
    then revoked the first one (2 INSERTs + 1 DELETE against the key cap).
    """
    monkeypatch.setenv("AM_AGENT_LABEL", "test-agent")
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-7",
                    "refresh_token": "REFRESH-7",
                    "user": {"id": "sub-7"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key7",
                    "key_id": "key-id-7",
                    "tenant_id": "sub-7",
                    "user_id": "sub-7",
                },
            ),
        ]
    )
    delete = Mock()
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", delete):
        code = cli.main(
            ["login", "--email", "user@example.com", "--password", "hunter2", "--host", "myhost"]
        )

    assert code == 0
    # Exactly two POSTs: /login then ONE /provision-key. No re-provision.
    assert post.call_count == 2
    urls = [c.args[0] for c in post.call_args_list]
    assert urls == [
        "http://test-orchestrator:8009/login",
        "http://test-orchestrator:8009/provision-key",
    ]
    # Zero revocations.
    delete.assert_not_called()
    # The single provision call carries host + label in its JSON body.
    provision_kwargs = post.call_args_list[1].kwargs
    assert provision_kwargs["json"] == {"host": "myhost", "label": "test-agent"}


def test_login_logout_round_trip_over_real_loopback_http(
    creds_path: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercise the production CLI HTTP client and credential file against a local broker."""
    requests: list[tuple[str, str, dict[str, str], dict[str, Any]]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            return

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length) or b"{}")

        def _respond(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            body = self._body()
            headers = {"authorization": self.headers.get("Authorization", "")}
            requests.append(("POST", self.path, headers, body))
            if self.path == "/login":
                if body != {"email": "cli@example.test", "password": "local-test-password"}:
                    self._respond(401, {"detail": "invalid test credentials"})
                    return
                self._respond(
                    200,
                    {"access_token": "local-access-token", "refresh_token": "local-refresh-token"},
                )
            elif self.path == "/provision-key":
                if headers["authorization"] != "Bearer local-access-token":
                    self._respond(401, {"detail": "missing bearer"})
                    return
                self._respond(
                    200,
                    {
                        "api_key": "sk_am_loopback_fixture",
                        "key_id": "loopback-key-id",
                        "tenant_id": "loopback-tenant",
                        "user_id": "loopback-user",
                    },
                )
            else:
                self._respond(404, {"detail": "not found"})

        def do_DELETE(self) -> None:
            requests.append(
                (
                    "DELETE",
                    self.path,
                    {"authorization": self.headers.get("Authorization", "")},
                    {},
                )
            )
            if (
                self.path == "/keys/loopback-key-id"
                and self.headers.get("Authorization") == "Bearer local-access-token"
            ):
                self._respond(200, {"revoked": True})
            else:
                self._respond(401, {"detail": "invalid revoke request"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(cli.ORCHESTRATOR_URL_ENV, f"http://127.0.0.1:{server.server_port}")
    try:
        assert (
            cli.main(
                [
                    "login",
                    "--email",
                    "cli@example.test",
                    "--password",
                    "local-test-password",
                    "--host",
                    "loopback-host",
                ]
            )
            == 0
        )
        saved = json.loads(Path(creds_path).read_text(encoding="utf-8"))
        assert stat.S_IMODE(os.stat(creds_path).st_mode) == 0o600
        assert saved["key_id"] == "loopback-key-id"
        assert saved["orchestrator_url"] == f"http://127.0.0.1:{server.server_port}"

        assert cli.main(["logout"]) == 0
        assert not os.path.exists(creds_path)
        assert [(method, path) for method, path, _, _ in requests] == [
            ("POST", "/login"),
            ("POST", "/provision-key"),
            ("DELETE", "/keys/loopback-key-id"),
        ]
        assert requests[1][2]["authorization"] == "Bearer local-access-token"
        assert requests[1][3] == {"host": "loopback-host", "label": "am-cli"}
        assert requests[2][2]["authorization"] == "Bearer local-access-token"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        capsys.readouterr()


def test_login_without_host_provisions_with_empty_payload(creds_path: str, no_prompt: None) -> None:
    """Without --host the provision payload stays {} (existing behavior)."""
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-8",
                    "refresh_token": "REFRESH-8",
                    "user": {"id": "sub-8"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key8",
                    "key_id": "key-id-8",
                    "tenant_id": "sub-8",
                    "user_id": "sub-8",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        code = cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    assert code == 0
    assert post.call_count == 2
    provision_kwargs = post.call_args_list[1].kwargs
    assert provision_kwargs["json"] == {}


def test_login_without_password_uses_prompted_email(
    creds_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("builtins.input", lambda *_: "user@example.com")
    monkeypatch.setattr(cli, "getpass", Mock(getpass=Mock(return_value="hunter2")))

    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-3",
                    "refresh_token": "REFRESH-3",
                    "user": {"id": "sub-3"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key3",
                    "key_id": "key-id-3",
                    "tenant_id": "sub-3",
                    "user_id": "sub-3",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        code = cli.main(["login"])

    assert code == 0
    with open(creds_path) as f:
        body = json.load(f)
    assert body["email"] == "user@example.com"


def test_login_prints_unauthorized_envelope_on_401(
    creds_path: str, no_prompt: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post = Mock(return_value=_fake_response(401, {"error": {"message": "Invalid login"}}))

    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        code = cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    assert code == 2
    captured = capsys.readouterr()
    # stderr may be prefixed with diagnostic warnings (e.g. --password argv
    # leak warning); find the JSON envelope line instead of assuming it's first.
    json_line = next(
        (line for line in captured.err.splitlines() if line.strip().startswith("{")),
        captured.err,
    )
    err = json.loads(json_line)["error"]
    assert err["code"] == "UNAUTHORIZED"


# --------------------------------------------------------------------------- #
# am logout
# --------------------------------------------------------------------------- #


def test_logout_revokes_key_and_removes_credentials(
    creds_path: str, no_prompt: None, capsys: pytest.CaptureFixture[str]
) -> None:
    # First log in to populate the credentials file.
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-4",
                    "refresh_token": "REFRESH-4",
                    "user": {"id": "sub-4"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key4",
                    "key_id": "key-id-4",
                    "tenant_id": "sub-4",
                    "user_id": "sub-4",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        code = cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])
    assert code == 0

    # Now logout should DELETE the key and remove the file.
    delete = Mock(return_value=_fake_response(200, {"revoked": True}))
    with patch.object(cli.httpx, "delete", delete):
        code = cli.main(["logout"])

    assert code == 0
    assert not os.path.isfile(creds_path)
    assert delete.call_count == 1
    args, kwargs = delete.call_args
    assert args[0] == "http://test-orchestrator:8009/keys/key-id-4"
    assert kwargs["headers"]["Authorization"] == "Bearer ACCESS-4"


def test_logout_when_no_credentials_prints_unauthorized(
    creds_path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Don't create any credentials file.
    code = cli.main(["logout"])
    assert code == 2
    err = json.loads(capsys.readouterr().err)["error"]
    assert err["code"] == "UNAUTHORIZED"


def test_logout_clears_local_state_even_if_revoke_fails(creds_path: str, no_prompt: None) -> None:
    # Populate creds.
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-5",
                    "refresh_token": "REFRESH-5",
                    "user": {"id": "sub-5"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key5",
                    "key_id": "key-id-5",
                    "tenant_id": "sub-5",
                    "user_id": "sub-5",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    # Delete fails (e.g. 404 because already revoked, or network down).
    delete = Mock(return_value=_fake_response(404, {"detail": "key not found"}))
    with patch.object(cli.httpx, "delete", delete):
        code = cli.main(["logout"])

    assert code == 0
    assert not os.path.isfile(creds_path)


# --------------------------------------------------------------------------- #
# am keys list
# --------------------------------------------------------------------------- #


def test_keys_list_calls_orchestrator_with_bearer(
    creds_path: str, no_prompt: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post = Mock(
        side_effect=[
            _fake_response(
                200,
                {
                    "access_token": "ACCESS-6",
                    "refresh_token": "REFRESH-6",
                    "user": {"id": "sub-6"},
                },
            ),
            _fake_response(
                200,
                {
                    "api_key": "sk_am_key6",
                    "key_id": "key-id-6",
                    "tenant_id": "sub-6",
                    "user_id": "sub-6",
                },
            ),
        ]
    )
    with patch.object(cli.httpx, "post", post), patch.object(cli.httpx, "delete", Mock()):
        cli.main(["login", "--email", "user@example.com", "--password", "hunter2"])

    get = Mock(
        return_value=_fake_response(
            200,
            {
                "keys": [
                    {
                        "key_id": "key-id-6",
                        "tenant": "sub-6",
                        "user_id": "sub-6",
                        "label": "am-cli",
                        "host": "test-host",
                        "status": "active",
                        "created_at": "2026-06-23T00:00:00+00:00",
                        "revoked_at": None,
                    }
                ]
            },
        )
    )
    # Discard the login stdout so the readouterr below only sees the keys output.
    capsys.readouterr()
    with patch.object(cli.httpx, "get", get):
        code = cli.main(["keys", "list", "--json"])

    assert code == 0
    args, kwargs = get.call_args
    assert args[0] == "http://test-orchestrator:8009/keys"
    assert kwargs["headers"]["Authorization"] == "Bearer ACCESS-6"
    out = capsys.readouterr().out
    keys = json.loads(out)
    assert keys[0]["key_id"] == "key-id-6"


def test_keys_list_include_revoked_passes_query_param(creds_path: str, no_prompt: None) -> None:
    _seed_login(creds_path)
    get = Mock(return_value=_fake_response(200, {"keys": []}))
    with patch.object(cli.httpx, "get", get):
        cli.main(["keys", "list", "--include-revoked"])
    args, _ = get.call_args
    assert args[0] == "http://test-orchestrator:8009/keys?include_revoked=true"


# --------------------------------------------------------------------------- #
# am keys revoke
# --------------------------------------------------------------------------- #


def test_keys_revoke_specific_key_id(creds_path: str, no_prompt: None) -> None:
    _seed_login(creds_path)
    delete = Mock(return_value=_fake_response(200, {"revoked": True}))
    with patch.object(cli.httpx, "delete", delete):
        code = cli.main(["keys", "revoke", "--key-id", "other-key-id"])

    assert code == 0
    args, _kwargs = delete.call_args
    assert args[0] == "http://test-orchestrator:8009/keys/other-key-id"


def test_keys_revoke_all_lists_then_deletes(creds_path: str, no_prompt: None) -> None:
    _seed_login(creds_path)
    get = Mock(
        return_value=_fake_response(
            200,
            {
                "keys": [
                    {"key_id": "k1", "status": "active"},
                    {"key_id": "k2", "status": "active"},
                    {"key_id": "k3", "status": "revoked"},
                ]
            },
        )
    )
    delete = Mock(return_value=_fake_response(200, {"revoked": True}))
    with patch.object(cli.httpx, "get", get), patch.object(cli.httpx, "delete", delete):
        code = cli.main(["keys", "revoke", "--all"])

    assert code == 0
    # Only active keys are revoked.
    assert delete.call_count == 2
    revoked = sorted(c.args[0] for c in delete.call_args_list)
    assert revoked == [
        "http://test-orchestrator:8009/keys/k1",
        "http://test-orchestrator:8009/keys/k2",
    ]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _seed_login(creds_path: str) -> None:
    """Write a credentials file directly so the test can skip the login flow."""
    body = {
        "access_token": "ACCESS-SEED",
        "refresh_token": "REFRESH-SEED",
        "key_id": "key-id-seed",
        "api_key": "sk_am_seed",
        "tenant_id": "sub-seed",
        "user_id": "sub-seed",
        "email": "user@example.com",
        "orchestrator_url": "http://test-orchestrator:8009",
    }
    import json as _json

    with open(creds_path, "w") as f:
        _json.dump(body, f)
    os.chmod(creds_path, stat.S_IRUSR | stat.S_IWUSR)
