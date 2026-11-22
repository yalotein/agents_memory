"""Local CLI-to-API login/key lifecycle E2E with a disposable Postgres."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
import uuid

import httpx
import pytest
import sqlalchemy as sa
import uvicorn
from _repo_test_support import _OWNER_URL

from agents_memory.memory import accounts, cli, keymint
from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

pytestmark = pytest.mark.e2e

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None or _OWNER_URL is None,
    reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN and AGENTS_MEMORY_MIGRATE_DSN)",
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
    email = f"cli-e2e-{uuid.uuid4().hex[:12]}@example.test"
    password = "local-only-password"
    monkeypatch.setenv("AGENTS_MEMORY_CREDENTIALS", str(tmp_path / "credentials.json"))

    from agents_memory.platform.app import create_app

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
    engine = sa.create_engine(  # owner: seeds and checks committed rows past RLS
        _OWNER_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    key_id: str | None = None
    team_id: str | None = None
    member_sub = f"cli-e2e-member-{uuid.uuid4().hex[:12]}"
    # Native account (0014): /login verifies the scrypt hash in Postgres.
    with engine.begin() as conn:
        sub = accounts.create_account(conn, email=email, password=password)["user_id"]
        accounts.ensure_pending(conn, member_sub)  # add-member needs an account
    try:
        deadline = time.monotonic() + 10
        while not api_server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert api_server.started, "local FastAPI server did not start"
        monkeypatch.setenv(cli.ORCHESTRATOR_URL_ENV, f"http://127.0.0.1:{api_port}")
        monkeypatch.setenv("HOME", str(tmp_path))  # config.toml lands in the tmp HOME

        def run(*argv: str, stdin: str = "") -> object:
            monkeypatch.setattr(
                "sys.stdin", io.StringIO(stdin)
            )  # not a TTY: the password is line one
            assert cli.main([*argv, "--json"]) == 0, argv
            return json.loads(capsys.readouterr().out)

        signed_in = run("auth", "login", "--email", email, stdin=f"{password}\n")
        assert signed_in["user_id"] == sub and signed_in["reused"] is False
        credentials_path = tmp_path / "credentials.json"
        saved = json.loads(credentials_path.read_text(encoding="utf-8"))["default"]
        key_id, plaintext = saved["key_id"], saved["api_key"]
        assert key_id == signed_in["key_id"] and plaintext.startswith("sk_am_")

        assert run("me", "language", "set", "zh") == {"user_id": sub, "language": "zh"}  # NEW-059
        assert run("auth", "whoami")["language"] == "zh"

        team_id = run("teams", "create", "remote CLI retention QA")["team_id"]
        assert [t["team_id"] for t in run("teams", "list")["teams"]] == [team_id]
        assert [m["user_id"] for m in run("teams", "members", "list", team_id)["members"]] == [sub]
        added = run(
            "teams", "members", "add", team_id, member_sub
        )  # an existing account: invited (MSEC-08)
        assert added["user_id"] == member_sub
        with engine.begin() as conn:
            member_key, _ = keymint.mint_key(
                conn, sub=member_sub, tenant=member_sub, user=member_sub
            )
        accepted = httpx.post(
            f"http://127.0.0.1:{api_port}/am/v1/invites/{added['invite_id']}/accept",
            headers={"Authorization": f"Bearer {member_key}"},
            timeout=10,
        )
        assert accepted.status_code == 200, accepted.text
        assert {m["user_id"] for m in run("teams", "members", "list", team_id)["members"]} == {
            sub,
            member_sub,
        }
        run("teams", "members", "remove", team_id, member_sub, "--yes")
        assert [m["user_id"] for m in run("teams", "members", "list", team_id)["members"]] == [sub]

        class _EmptyIndex:
            is_noop = False

            def list_corpus_documents(self, _team: str, bind: bool = True) -> dict:
                return {"dataset_id": "qa-empty-dataset", "documents": []}

            def delete_memory(self, _team: str, _event_id: str) -> bool:
                return True

            def delete_corpus_document(self, _dataset: str, _document: str) -> bool:
                return True

        class _IndexFactory:
            @staticmethod
            def from_env() -> _EmptyIndex:
                return _EmptyIndex()

        app_module = __import__("agents_memory.platform.app", fromlist=["app"])
        monkeypatch.setattr(app_module, "RagflowIndex", _IndexFactory)

        policy = run("teams", "retention", "set", team_id, "30")
        assert policy["retention_days"] == 30 and policy["document_retention_days"] is None
        assert run("teams", "retention", "run", team_id, "--dry-run")["dry_run"] is True

        with engine.connect() as conn:
            row = conn.execute(
                sa.text(
                    "SELECT status, tenant, user_id, sub FROM agents_memory.api_keys WHERE id = :key_id"
                ),
                {"key_id": key_id},
            ).one()
        assert tuple(row) == ("active", sub, sub, sub)

        assert cli.main(["auth", "logout", "--yes"]) == 0
        assert not credentials_path.exists()
        with engine.connect() as conn:
            status, stored_hash = conn.execute(
                sa.text("SELECT status, key_hash FROM agents_memory.api_keys WHERE id = :key_id"),
                {"key_id": key_id},
            ).one()
        assert status == "revoked" and stored_hash != plaintext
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
        with engine.begin() as conn:  # auth_tokens cascade with the account
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE sub = :m"), {"m": member_sub}
            )
            conn.execute(
                sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"),
                {"u": [sub, member_sub]},
            )
        engine.dispose()
        capsys.readouterr()
