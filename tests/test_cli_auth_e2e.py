"""Local CLI-to-API login/key lifecycle E2E with a disposable Postgres."""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
import sqlalchemy as sa
import uvicorn

from extensions.memory import cli
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

pytestmark = pytest.mark.e2e

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None,
    reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)",
)


def _free_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@requires_db
def test_cli_login_provision_logout_against_local_api_and_postgres(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Run real CLI HTTP calls through FastAPI and verify actual DB revocation."""
    sub = f"cli-loopback-{uuid.uuid4().hex[:16]}"
    access_token = "loopback-auth-access-token"
    auth_requests: list[tuple[str, str, dict]] = []

    class AuthHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            return

        def _respond(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            query = parse_qs(urlparse(self.path).query)
            auth_requests.append(("POST", self.path, body))
            if query.get("grant_type") == ["password"]:
                self._respond(
                    200,
                    {
                        "access_token": access_token,
                        "refresh_token": "loopback-refresh-token",
                        "token_type": "bearer",
                        "expires_in": 3600,
                        "user": {"id": sub, "email": "cli-e2e@example.test"},
                    },
                )
            else:
                self._respond(400, {"message": "unsupported grant"})

        def do_GET(self) -> None:
            auth_requests.append(("GET", self.path, {}))
            if (
                self.path == "/auth/v1/user"
                and self.headers.get("Authorization") == f"Bearer {access_token}"
            ):
                self._respond(
                    200,
                    {
                        "id": sub,
                        "aud": "authenticated",
                        "role": "authenticated",
                        "email": "cli-e2e@example.test",
                    },
                )
            else:
                self._respond(401, {"msg": "invalid token"})

    auth_server = ThreadingHTTPServer(("127.0.0.1", 0), AuthHandler)
    auth_thread = threading.Thread(target=auth_server.serve_forever, daemon=True)
    auth_thread.start()

    monkeypatch.setenv("SUPABASE_URL", f"http://127.0.0.1:{auth_server.server_port}")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "loopback-e2e-anon-key")
    monkeypatch.delenv("SUPABASE_JWT_AUD", raising=False)
    monkeypatch.setenv("AGENTS_MEMORY_CREDENTIALS", str(tmp_path / "credentials.json"))

    from extensions.custom_services.langchain_agent.app import create_app

    api_port = _free_loopback_port()
    api_server = uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host="127.0.0.1",
            port=api_port,
            log_level="critical",
            access_log=False,
        )
    )
    api_thread = threading.Thread(target=api_server.run, daemon=True)
    api_thread.start()
    engine = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    key_id: str | None = None
    team_id: str | None = None
    try:
        deadline = time.monotonic() + 10
        while not api_server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert api_server.started, "local FastAPI server did not start"
        monkeypatch.setenv(cli.ORCHESTRATOR_URL_ENV, f"http://127.0.0.1:{api_port}")

        assert (
            cli.main(
                [
                    "login",
                    "--email",
                    "cli-e2e@example.test",
                    "--password",
                    "local-only-password",
                    "--host",
                    "qa-loopback",
                ]
            )
            == 0
        )
        credentials_path = tmp_path / "credentials.json"
        credentials = json.loads(credentials_path.read_text(encoding="utf-8"))
        key_id = credentials["key_id"]
        plaintext = credentials["api_key"]
        assert credentials["tenant_id"] == sub
        assert plaintext.startswith("sk_am_")
        capsys.readouterr()  # discard login output before parsing later --json responses

        assert cli.main(
            ["teams", "create", "--name", "remote CLI retention QA", "--json"]
        ) == 0
        created_team = json.loads(capsys.readouterr().out)
        team_id = created_team["team"]
        assert created_team["created_by"] == sub

        assert cli.main(["teams", "list", "--json"]) == 0
        listed_teams = json.loads(capsys.readouterr().out)
        assert [row["team_id"] for row in listed_teams] == [team_id]

        member_sub = f"cli-e2e-member-{uuid.uuid4().hex[:12]}"
        assert cli.main(["teams", "members", team_id, "--json"]) == 0
        owner_members = json.loads(capsys.readouterr().out)
        assert [row["user_id"] for row in owner_members] == [sub]

        assert cli.main(
            ["teams", "add-member", team_id, "--user", member_sub, "--json"]
        ) == 0
        added_member = json.loads(capsys.readouterr().out)
        assert added_member == {"team": team_id, "user_id": member_sub, "role": "member"}
        assert cli.main(["teams", "members", team_id, "--json"]) == 0
        assert {row["user_id"] for row in json.loads(capsys.readouterr().out)} == {
            sub,
            member_sub,
        }
        assert cli.main(
            ["teams", "remove-member", team_id, "--user", member_sub, "--json"]
        ) == 0
        assert json.loads(capsys.readouterr().out) == {
            "tenant": team_id,
            "removed": member_sub,
        }
        assert cli.main(["teams", "members", team_id, "--json"]) == 0
        assert [row["user_id"] for row in json.loads(capsys.readouterr().out)] == [sub]

        class _EmptyIndex:
            is_noop = False

            def list_corpus_documents(self, _team: str) -> dict:
                return {"dataset_id": "qa-empty-dataset", "documents": []}

            def delete_memory(self, _team: str, _event_id: str) -> bool:
                return True

            def delete_corpus_document(self, _dataset: str, _document: str) -> bool:
                return True

        class _IndexFactory:
            @staticmethod
            def from_env() -> _EmptyIndex:
                return _EmptyIndex()

        app_module = __import__(
            "extensions.custom_services.langchain_agent.app", fromlist=["app"]
        )
        monkeypatch.setattr(app_module, "RagflowIndex", _IndexFactory)

        assert cli.main(
            ["teams", "retention", "set", team_id, "--days", "30", "--json"]
        ) == 0
        policy = json.loads(capsys.readouterr().out)
        assert policy == {
            "team": team_id, "retention_days": 30, "document_retention_days": None, "set_by": sub
        }

        assert cli.main(["teams", "retention", "enforce", team_id, "--json"]) == 0
        enforced = json.loads(capsys.readouterr().out)
        assert enforced["team"] == team_id
        assert enforced["actor"] == sub
        assert enforced["retention_days"] == 30
        assert enforced["corpus_purged"] == 0

        with engine.connect() as conn:
            row = conn.execute(
                sa.text(
                    "SELECT status, tenant, user_id, sub, host FROM agents_memory.api_keys "
                    "WHERE id = :key_id"
                ),
                {"key_id": key_id},
            ).one()
        assert tuple(row) == ("active", sub, sub, sub, "qa-loopback")

        assert cli.main(["logout"]) == 0
        assert not credentials_path.exists()
        with engine.connect() as conn:
            status = conn.execute(
                sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :key_id"),
                {"key_id": key_id},
            ).scalar_one()
        assert status == "revoked"
        assert [
            method
            for method, path, _body in auth_requests
            if path.endswith("/token?grant_type=password")
        ] == ["POST"]
        assert any(
            method == "GET" and path == "/auth/v1/user" for method, path, _body in auth_requests
        )
        with engine.connect() as conn:
            stored_hash = conn.execute(
                sa.text("SELECT key_hash FROM agents_memory.api_keys WHERE id = :key_id"),
                {"key_id": key_id},
            ).scalar_one()
        assert stored_hash != plaintext
        capsys.readouterr()
    finally:
        api_server.should_exit = True
        api_thread.join(timeout=10)
        if key_id:
            with engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.api_keys WHERE id = :key_id"),
                    {"key_id": key_id},
                )
        if team_id:
            with engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM agents_memory.investigation_events WHERE tenant = :t"),
                    {"t": team_id},
                )
                conn.execute(
                    sa.text("DELETE FROM agents_memory.team_policies WHERE tenant = :t"),
                    {"t": team_id},
                )
                conn.execute(
                    sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
                    {"t": team_id},
                )
                conn.execute(
                    sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                    {"t": team_id},
                )
                conn.execute(
                    sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
                    {"t": team_id},
                )
        auth_server.shutdown()
        auth_thread.join(timeout=5)
        auth_server.server_close()
        engine.dispose()
        capsys.readouterr()
