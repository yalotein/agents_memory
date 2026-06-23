"""Tests for the ``am`` CLI (T5).

The CLI is intentionally thin: it resolves the same API-key identity as the MCP
server, calls the same repo methods, and maps structured failures to closed JSON
envelopes on stderr. DB-backed tests reuse the bound-repo / rollback fixture
idiom from ``test_repo.py`` and ``test_server.py`` so no rows persist.
"""

from __future__ import annotations

import json
import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory import cli
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo, Scope
from extensions.memory.server import API_KEY_ENV

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)

TENANT = "t_cli_test"
USER = "u_cli_test"
_DEAD_URL = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)


def _seed_key(conn: sa.Connection, *, tenant: str = TENANT, user: str = USER) -> str:
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": tenant, "u": user},
    )
    return plaintext


@pytest.fixture
def api_key(conn: sa.Connection) -> str:
    return _seed_key(conn)


@pytest.fixture
def bind_cli_repo(monkeypatch: pytest.MonkeyPatch, repo: MemoryRepo) -> None:
    monkeypatch.setattr(cli, "_repo_from_env", lambda: repo)


@pytest.fixture(autouse=True)
def clear_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    monkeypatch.delenv("AGENTS_MEMORY_DEMO_KEY", raising=False)


def _run(
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> tuple[int, str, str]:
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _stderr_error(stderr: str) -> dict:
    return json.loads(stderr)["error"]


@requires_db
def test_investigations_lists_only_the_callers_investigations(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope, title="Caller FTO")
    repo.record_finding(scope, summary="decided caller finding", status="decided")
    repo.record_finding(scope, summary="open caller finding", status="open")
    repo.record_ruled_out(scope, direction="caller dead end", reason="cost")
    repo.record_claim_provenance(
        scope, claim="caller claim", source_ref="US1", quote="receipt", stance="support"
    )

    other_key = _seed_key(conn, tenant="other_tenant", user="other_user")

    code, stdout, stderr = _run(capsys, ["investigations", "--api-key", api_key, "--json"])

    assert code == 0, stderr
    rows = json.loads(stdout)
    assert [row["id"] for row in rows] == [inv]
    assert rows[0]["title"] == "Caller FTO"
    assert rows[0]["finding_count"] == 2
    assert rows[0]["ruled_out_count"] == 1
    assert rows[0]["provenance_count"] == 1
    assert rows[0]["last_activity"]

    code, stdout, stderr = _run(capsys, ["investigations", "--api-key", other_key, "--json"])

    assert code == 0, stderr
    assert json.loads(stdout) == []


@requires_db
def test_recall_json_matches_repo_recall(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope, title="Recall parity")
    repo.record_finding(scope, summary="claim 1 is anticipated", status="decided")
    repo.record_finding(scope, summary="claim 4 still needs evidence", status="open")
    repo.record_claim_provenance(
        scope,
        claim="claim 1 is anticipated",
        source_ref="US2",
        quote="exact quote",
        stance="contradict",
    )

    code, stdout, stderr = _run(capsys, ["recall", inv, "--api-key", api_key, "--json"])

    assert code == 0, stderr
    assert json.loads(stdout) == repo.recall(scope).to_dict()


@requires_db
def test_recall_unknown_id_prints_not_found_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["recall", str(uuid.uuid4()), "--api-key", api_key, "--json"],
    )

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"


@requires_db
@pytest.mark.parametrize(
    ("argv_key", "expected_reason"),
    [
        (None, "missing"),
        ("sk_wrong_prefix", "bad_prefix"),
        (generate_key()[0], "unknown"),
    ],
)
def test_auth_failures_print_unauthorized_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    argv_key: str | None,
    expected_reason: str,
) -> None:
    argv = ["investigations"]
    if argv_key is not None:
        argv.extend(["--api-key", argv_key])

    code, stdout, stderr = _run(capsys, argv)

    assert code == 2
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "UNAUTHORIZED"
    assert err["details"]["reason"] == expected_reason


def test_dsn_down_prints_store_unavailable_envelope(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dead_repo = MemoryRepo.from_url(_DEAD_URL, connect_timeout=2)
    monkeypatch.setenv(APP_DSN_ENV, _DEAD_URL)
    monkeypatch.setattr(cli, "_repo_from_env", lambda: dead_repo)
    key, _ = generate_key()

    try:
        code, stdout, stderr = _run(capsys, ["investigations", "--api-key", key])
    finally:
        dead_repo.dispose()

    assert code == 4
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "MEMORY_STORE_UNAVAILABLE"
    assert err["details"]["cause"] in {"OperationalError", "TimeoutError"}


@requires_db
def test_demo_key_env_is_used_when_api_key_env_is_absent(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    repo.start_investigation(Scope(TENANT, USER, namespace="investigation", thread_id=inv), title="Demo env")
    monkeypatch.setenv("AGENTS_MEMORY_DEMO_KEY", api_key)

    code, stdout, stderr = _run(capsys, ["investigations", "--json"])

    assert code == 0, stderr
    assert json.loads(stdout)[0]["id"] == inv


@requires_db
def test_api_key_flag_can_precede_subcommand(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    repo.start_investigation(Scope(TENANT, USER, namespace="investigation", thread_id=inv), title="Root flag")

    code, stdout, stderr = _run(capsys, ["--api-key", api_key, "investigations", "--json"])

    assert code == 0, stderr
    assert json.loads(stdout)[0]["id"] == inv
