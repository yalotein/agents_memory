"""Tests for the ``am`` CLI (T5).

The CLI is intentionally thin: it resolves the same API-key identity as the MCP
server, calls the same repo methods, and maps structured failures to closed JSON
envelopes on stderr. DB-backed tests reuse the bound-repo / rollback fixture
idiom from ``test_repo.py`` and ``test_server.py`` so no rows persist.

The CLI-parity tests (2026-09-27) additionally cover: the ``--since``/``--until``
window flags (half-open ``[since, until)``, UTC — the exact
``repo._parse_time_window`` contract the MCP tools expose), opt-in
``--cross-scope`` recall, the ``redact-quote`` verb, the investigations listing
filter for general-memory event groups, the ``start`` / ``ruled-out`` /
``remember`` / ``forget`` memory verbs (stream C four-surface parity), and the
Postgres-native ``keys mint/list/revoke --local`` bootstrap over
``AGENTS_MEMORY_DSN``.
The ``--local`` key tests COMMIT to the real store (that is the point of the
bootstrap path), so each one deletes its key rows in a ``finally`` block.
"""

from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory import accounts, cli, teams
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo, Recall, Scope
from extensions.memory.server import API_KEY_ENV

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Identities are self-consistent (tenant == user): the 0005 api_keys
# shared-scope trigger rejects any other non-team key. Isolation tests seed a
# second self-consistent identity ("user_b") instead.
TENANT = "u_cli_test"
USER = TENANT
_DEAD_URL = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"
# Unanchored counterpart of teams.TEAM_ID_RE for finding a team id inside a
# printed line (TEAM_ID_RE itself is ^$-anchored and only matches whole ids).
_TEAM_ID_SEARCH = re.compile(r"team_[0-9a-f]{32}")



def test_cli_is_a_package_of_bounded_modules():
    pkg = Path(cli.__file__).parent
    assert Path(cli.__file__).name == "__init__.py"
    for path in pkg.glob("*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    from extensions.memory.cli import local

    src = inspect.getsource(local._local_store.__wrapped__)
    assert "_local_engine()" in src and "create_engine" not in src


def test_module_main_prints_help():
    r = subprocess.run(
        [sys.executable, "-m", "extensions.memory.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0 and r.stdout.startswith("usage: am")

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
    monkeypatch.delenv(cli.TEAM_KEYRING_PATH_ENV, raising=False)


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

    other_key = _seed_key(conn, tenant="user_b", user="user_b")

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
    assert err["code"] == "STORE_UNAVAILABLE"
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


# --------------------------------------------------------------------------- #
# CLI parity (2026-09-27) — window flags, cross-scope, redact-quote            #
# --------------------------------------------------------------------------- #

_TS = "2026-09-21T12:00:00+00:00"


def _insert_finding_at(
    conn: sa.Connection,
    scope: Scope,
    *,
    summary: str,
    status: str,
    created_at: str,
) -> None:
    """Direct-insert one findings row at an exact created_at (exact boundaries)."""
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.investigation_events
                (id, investigation_id, tenant, user_id, verb, event_version,
                 payload, created_at)
            VALUES
                (:eid, :g, :t, :u, 'finding_recorded', 1, '{}'::jsonb, :ts)
            """
        ),
        {"eid": event_id, "g": scope.event_group_id(), "t": scope.tenant,
         "u": scope.user_id, "ts": created_at},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.findings
                (investigation_id, tenant, user_id, event_id, summary, status,
                 created_at)
            VALUES
                (:g, :t, :u, :eid, :s, :st, :ts)
            """
        ),
        {"g": scope.event_group_id(), "t": scope.tenant, "u": scope.user_id,
         "eid": event_id, "s": summary, "st": status, "ts": created_at},
    )


@requires_db
def test_recall_window_kwargs_pass_through(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    """`--since/--until` reach repo.recall verbatim; the CLI adds no parsing."""
    captured: dict = {}
    repo = MemoryRepo.bound(conn)
    monkeypatch.setattr(cli, "_repo_from_env", lambda: repo)

    def fake_recall(scope: Scope, *, use_llm: bool = True, since=None, until=None):
        captured.update(scope=scope, use_llm=use_llm, since=since, until=until)
        return Recall(investigation_id=scope.thread_id, why="stub")

    monkeypatch.setattr(repo, "recall", fake_recall)
    inv = str(uuid.uuid4())

    code, _stdout, stderr = _run(
        capsys,
        ["recall", inv, "--since", "2026-09-21T03:04:05", "--until", "2026-09-22",
         "--api-key", api_key],
    )

    assert code == 0, stderr
    assert captured["since"] == "2026-09-21T03:04:05"
    assert captured["until"] == "2026-09-22"
    # conftest clears LLM env -> heuristic path, same as the MCP surface.
    assert captured["use_llm"] is False
    assert captured["scope"].thread_id == inv


@requires_db
def test_recall_window_delegates_to_repo_parse_time_window(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    """Window validation happens at the CLI seam via repo._parse_time_window,
    even when the repo verb itself is stubbed out."""
    calls: list = []
    real_parse = cli.repo_verbs._parse_time_window

    def spy(since, until):
        calls.append((since, until))
        return real_parse(since, until)

    monkeypatch.setattr(cli.repo_verbs, "_parse_time_window", spy)
    repo = MemoryRepo.bound(conn)
    monkeypatch.setattr(cli, "_repo_from_env", lambda: repo)
    monkeypatch.setattr(
        repo, "recall", lambda *a, **k: Recall(investigation_id="x", why="stub")
    )

    code, _stdout, stderr = _run(
        capsys, ["recall", str(uuid.uuid4()), "--since", "2026-09-21", "--api-key", api_key]
    )

    assert code == 0, stderr
    assert calls == [("2026-09-21", None)]


@requires_db
def test_recall_since_until_boundary_semantics(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    """Half-open [since, until) over the CLI flags: row AT since is in, AT until is out."""
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    _insert_finding_at(conn, scope, summary="boundary finding", status="decided", created_at=_TS)

    def has_finding(extra: list[str]) -> bool:
        code, stdout, stderr = _run(capsys, ["recall", inv, "--api-key", api_key, *extra])
        assert code == 0, stderr
        return "boundary finding" in stdout

    # since is INCLUSIVE: a window starting exactly at created_at includes the row.
    assert has_finding(["--since", _TS])
    # until is EXCLUSIVE: a window ending exactly at created_at excludes the row.
    assert not has_finding(["--until", _TS])
    assert has_finding(["--since", "2026-09-21T00:00:00+00:00", "--until", "2026-09-22T00:00:00+00:00"])
    assert not has_finding(["--since", "2999-01-01"])
    # No window -> unchanged default behavior.
    assert has_finding([])


@requires_db
@pytest.mark.parametrize(
    "extra",
    [
        ["--since", "not-a-date"],
        ["--until", "2026-02-30"],  # invalid calendar date
        ["--since", "2026-09-22", "--until", "2026-09-21"],  # reversed window
    ],
    ids=["bad-since", "bad-until", "reversed"],
)
def test_recall_bad_window_prints_validation_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
    extra: list[str],
) -> None:
    code, stdout, stderr = _run(
        capsys, ["recall", str(uuid.uuid4()), "--api-key", api_key, *extra]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] in {"since", "until"}


@requires_db
def test_recall_cross_scope_unions_namespaces_and_isolates(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    api_key: str,
) -> None:
    """`am recall --cross-scope` mirrors MCP `recall(cross_scope=true)`:
    unions the caller's own namespaces; another user's key still sees nothing."""
    repo.record_memory(Scope(TENANT, USER, namespace="default", thread_id="t1"),
                       content="personal preference", kind="preference")
    repo.record_memory(Scope(TENANT, USER, namespace="agent", thread_id="s1"),
                       content="orchestrator episode", kind="episode")

    code, stdout, stderr = _run(capsys, ["recall", "--cross-scope", "--json", "--api-key", api_key])

    assert code == 0, stderr
    contents = {m["content"] for m in json.loads(stdout)}
    assert contents == {"personal preference", "orchestrator episode"}

    other_key = _seed_key(conn, tenant="user_b", user="user_b")
    code, stdout, stderr = _run(
        capsys, ["recall", "--cross-scope", "--json", "--api-key", other_key]
    )

    assert code == 0, stderr
    assert json.loads(stdout) == []


@requires_db
def test_recall_cross_scope_passes_flag_and_window(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    """Cross-scope mode wires repo.recall_memories with cross_scope=True and the
    MCP-default namespace/thread scope (cross_scope ignores both)."""
    captured: dict = {}
    repo = MemoryRepo.bound(conn)
    monkeypatch.setattr(cli, "_repo_from_env", lambda: repo)

    def fake(scope: Scope, *, query=None, kind=None, limit=10, since=None, until=None,
             cross_scope=False):
        captured.update(scope=scope, query=query, kind=kind, limit=limit,
                        since=since, until=until, cross_scope=cross_scope)
        return []

    monkeypatch.setattr(repo, "recall_memories", fake)

    code, _stdout, stderr = _run(
        capsys,
        ["recall", "--cross-scope", "--since", "2026-09-21", "--api-key", api_key],
    )

    assert code == 0, stderr
    assert captured["cross_scope"] is True
    assert captured["since"] == "2026-09-21"
    assert captured["limit"] == 10
    assert captured["scope"].namespace == "default"
    assert captured["scope"].thread_id == "default"


@requires_db
@pytest.mark.parametrize(
    ("argv", "field"),
    [
        (["recall"], "investigation_id"),
        (["recall", str(uuid.uuid4()), "--cross-scope"], "cross_scope"),
    ],
    ids=["neither", "both"],
)
def test_recall_target_is_investigation_id_xor_cross_scope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
    argv: list[str],
    field: str,
) -> None:
    code, stdout, stderr = _run(capsys, [*argv, "--api-key", api_key])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == field


@requires_db
def test_investigations_window_kwargs_pass_through(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    captured: dict = {}
    repo = MemoryRepo.bound(conn)
    monkeypatch.setattr(cli, "_repo_from_env", lambda: repo)

    def fake(scope, *, since=None, until=None):
        captured.update(
            tenant=scope.tenant, user_id=scope.user_id, since=since, until=until
        )
        return []

    monkeypatch.setattr(repo, "list_investigations", fake)

    code, _stdout, stderr = _run(
        capsys,
        ["investigations", "--since", "2026-09-21", "--until", "2026-09-22",
         "--api-key", api_key],
    )

    assert code == 0, stderr
    assert captured == {
        "tenant": TENANT,
        "user_id": USER,
        "since": "2026-09-21",
        "until": "2026-09-22",
    }


@requires_db
def test_investigations_team_key_lists_team_investigations(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
) -> None:
    """The ``am investigations`` listing goes through ``scope_for``: under a
    team key it surfaces the whole team's investigations (M2 shared reads)."""
    team = f"team_{uuid.uuid4().hex}"
    member = f"u_{uuid.uuid4().hex[:12]}"
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:t, 'CLI Team', :c)
            """
        ),
        {"t": team, "c": USER},
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, 'member', :c)
            """
        ),
        {"t": team, "u": member, "c": USER},
    )
    team_key = _seed_key(conn, tenant=team, user=member)

    inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(team, member, namespace="investigation", thread_id=inv, shared=True),
        title="CLI team study",
    )

    code, stdout, stderr = _run(
        capsys, ["investigations", "--json", "--api-key", team_key]
    )

    assert code == 0, stderr
    rows = json.loads(stdout)
    row = next((r for r in rows if r["id"] == inv), None)
    assert row is not None and row["title"] == "CLI team study"


@requires_db
def test_investigations_window_filters_activity(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    _insert_finding_at(conn, scope, summary="w finding", status="open", created_at=_TS)

    def ids(extra: list[str]) -> list[str]:
        code, stdout, stderr = _run(capsys, ["investigations", "--json", "--api-key", api_key, *extra])
        assert code == 0, stderr
        return [row["id"] for row in json.loads(stdout)]

    # since inclusive at the activity instant -> surfaces.
    assert ids(["--since", _TS]) == [inv]
    # until exclusive at the activity instant -> nothing in window.
    assert ids(["--until", _TS]) == []
    assert ids(["--since", "2999-01-01"]) == []


@requires_db
def test_investigations_bad_window_prints_validation_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["investigations", "--api-key", api_key, "--until", "not-a-date"]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "until"


@requires_db
def test_investigations_omits_general_memory_event_groups(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    """The listing must not surface general-memory event groups (uuid5 synthetic
    group ids, title-less, zero counts) as if they were investigations."""
    inv = str(uuid.uuid4())
    repo.start_investigation(Scope(TENANT, USER, namespace="investigation", thread_id=inv),
                             title="Real case")
    repo.record_memory(Scope(TENANT, USER, namespace="default", thread_id="notes"),
                       content="just a note", kind="note")

    code, stdout, stderr = _run(capsys, ["investigations", "--json", "--api-key", api_key])

    assert code == 0, stderr
    rows = json.loads(stdout)
    assert [row["id"] for row in rows] == [inv]
    assert rows[0]["title"] == "Real case"


@requires_db
def test_redact_quote_happy_path_is_scoped_and_idempotent(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope, title="PII case")
    prov = repo.record_claim_provenance(
        scope, claim="claim A", source_ref="US1", quote="secret quote", stance="support"
    )
    provenance_id = prov["provenance_id"]

    code, _stdout, stderr = _run(
        capsys, ["redact-quote", provenance_id, "--investigation", inv, "--api-key", api_key]
    )

    assert code == 0, stderr
    rows = repo.provenance_for(scope, "claim A")
    assert rows[0]["provenance_id"] == provenance_id
    assert rows[0]["quote"] is None
    assert rows[0]["redacted"] is True

    # Idempotent replay: re-redacting is a no-op success (MCP contract).
    code, _stdout, stderr = _run(
        capsys, ["redact-quote", provenance_id, "--investigation", inv, "--api-key", api_key]
    )
    assert code == 0, stderr


@requires_db
def test_redact_quote_json_output(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    prov = repo.record_claim_provenance(
        scope, claim="claim B", source_ref="US2", quote="other secret", stance="support"
    )

    code, stdout, stderr = _run(
        capsys,
        ["redact-quote", prov["provenance_id"], "--investigation", inv,
         "--json", "--api-key", api_key],
    )

    assert code == 0, stderr
    body = json.loads(stdout)
    assert body["provenance_id"] == prov["provenance_id"]
    assert body["redacted"] is True


@requires_db
def test_redact_quote_cross_user_is_not_found(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    prov = repo.record_claim_provenance(
        scope, claim="claim C", source_ref="US3", quote="top secret", stance="support"
    )
    other_key = _seed_key(conn, tenant="user_b", user="user_b")

    code, stdout, stderr = _run(
        capsys,
        ["redact-quote", prov["provenance_id"], "--investigation", inv,
         "--api-key", other_key],
    )

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"
    # Owner's quote is untouched.
    rows = repo.provenance_for(scope, "claim C")
    assert rows[0]["quote"] == "top secret"
    assert rows[0]["redacted"] is False


@requires_db
@pytest.mark.parametrize(
    ("provenance_id", "expected_code", "expected_err"),
    [
        (str(uuid.uuid4()), 3, "NOT_FOUND"),  # unknown id in own scope
        ("not-a-uuid", 3, "VALIDATION_ERROR"),  # malformed id
    ],
    ids=["unknown", "malformed"],
)
def test_redact_quote_unknown_or_malformed_id(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
    provenance_id: str,
    expected_code: int,
    expected_err: str,
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["redact-quote", provenance_id, "--investigation", str(uuid.uuid4()),
         "--api-key", api_key],
    )

    assert code == expected_code
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == expected_err


@requires_db
def test_redact_quote_requires_investigation_flag(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["redact-quote", str(uuid.uuid4()), "--api-key", api_key]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "investigation"


# --------------------------------------------------------------------------- #
# CLI parity (2026-09-27, stream C) — start / ruled-out / remember / forget    #
# --------------------------------------------------------------------------- #


@requires_db
def test_start_mints_uuid_that_appears_in_investigations(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["start", "--title", "CLI minted case", "--json", "--api-key", api_key]
    )

    assert code == 0, stderr
    body = json.loads(stdout)
    inv = body["investigation_id"]
    uuid.UUID(inv)  # server-grade id, minted by the CLI exactly like the MCP server
    assert body["title"] == "CLI minted case"

    code, stdout, stderr = _run(capsys, ["investigations", "--json", "--api-key", api_key])
    assert code == 0, stderr
    rows = json.loads(stdout)
    assert [row["id"] for row in rows] == [inv]
    assert rows[0]["title"] == "CLI minted case"


@requires_db
def test_start_resume_with_existing_id_is_idempotent(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    for _ in range(2):
        code, stdout, stderr = _run(
            capsys,
            ["start", "--investigation-id", inv, "--title", "Resume me",
             "--json", "--api-key", api_key],
        )
        assert code == 0, stderr
        assert json.loads(stdout)["investigation_id"] == inv

    # One investigation, no duplicate start events.
    code, stdout, stderr = _run(capsys, ["investigations", "--json", "--api-key", api_key])
    assert code == 0, stderr
    assert [row["id"] for row in json.loads(stdout)] == [inv]
    assert repo.recall(
        Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    ).investigation_id == inv


@requires_db
def test_start_malformed_id_prints_validation_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["start", "--investigation-id", "not-a-uuid", "--api-key", api_key]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "thread_id"


@requires_db
def test_ruled_out_lists_directions_with_reasons(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    inv = str(uuid.uuid4())
    scope = Scope(TENANT, USER, namespace="investigation", thread_id=inv)
    repo.start_investigation(scope, title="Dead ends")
    repo.record_ruled_out(scope, direction="material swap", reason="too costly")

    code, stdout, stderr = _run(capsys, ["ruled-out", inv, "--json", "--api-key", api_key])

    assert code == 0, stderr
    rows = json.loads(stdout)
    assert rows == repo.what_have_we_ruled_out(scope)
    assert rows[0]["direction"] == "material swap"
    assert rows[0]["reason"] == "too costly"

    code, stdout, stderr = _run(capsys, ["ruled-out", inv, "--api-key", api_key])
    assert code == 0, stderr
    assert "material swap" in stdout
    assert "too costly" in stdout


@requires_db
def test_ruled_out_unknown_investigation_is_not_found(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["ruled-out", str(uuid.uuid4()), "--api-key", api_key]
    )

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"


@requires_db
def test_remember_then_forget_roundtrip(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["remember", "we always use pytest", "--kind", "preference",
         "--namespace", "project-x", "--thread", "t1",
         "--tags", '{"team": "wedge"}', "--json", "--api-key", api_key],
    )

    assert code == 0, stderr
    body = json.loads(stdout)
    memory_id = body["memory_id"]
    uuid.UUID(memory_id)
    assert body["kind"] == "preference"

    scope = Scope(TENANT, USER, namespace="project-x", thread_id="t1")
    rows = repo.recall_memories(scope)
    assert [r["content"] for r in rows] == ["we always use pytest"]
    assert rows[0]["tags"] == {"team": "wedge"}

    code, stdout, stderr = _run(
        capsys, ["forget", memory_id, "--namespace", "project-x", "--thread", "t1",
                 "--json", "--api-key", api_key]
    )
    assert code == 0, stderr
    assert json.loads(stdout)["status"] == "forgotten"

    # Soft-delete: the row is redacted and drops out of active recall.
    assert repo.recall_memories(scope) == []
    # ...and re-forgetting is an idempotent no-op success (MCP forget contract).
    code, _stdout, stderr = _run(
        capsys, ["forget", memory_id, "--namespace", "project-x", "--thread", "t1",
                 "--api-key", api_key]
    )
    assert code == 0, stderr


@requires_db
def test_remember_routes_scope_construction_through_scope_for(
    monkeypatch: pytest.MonkeyPatch,
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    """The CLI's inline ``Scope(...)`` sites route through the one shared
    builder (design §4.4), which derives ``shared`` from the identity."""
    calls: list[tuple[object, str, str]] = []
    real = cli.repo_verbs.scope_for

    def recording(identity: object, namespace: str, thread_id: str) -> Scope:
        calls.append((identity, namespace, thread_id))
        return real(identity, namespace, thread_id)

    monkeypatch.setattr(cli.repo_verbs, "scope_for", recording)

    code, _stdout, stderr = _run(
        capsys,
        ["remember", "seam check", "--namespace", "project-x", "--thread", "t1",
         "--json", "--api-key", api_key],
    )

    assert code == 0, stderr
    assert len(calls) == 1
    identity, namespace, thread_id = calls[0]
    assert (identity.tenant, identity.user) == (TENANT, USER)
    assert (namespace, thread_id) == ("project-x", "t1")


@requires_db
def test_forget_unknown_or_malformed_memory_id(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, _stdout, stderr = _run(capsys, ["forget", str(uuid.uuid4()), "--api-key", api_key])
    assert code == 3
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"

    code, _stdout, stderr = _run(capsys, ["forget", "not-a-uuid", "--api-key", api_key])
    assert code == 3
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "memory_id"


@requires_db
def test_forget_cross_user_memory_is_not_found(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    api_key: str,
) -> None:
    scope = Scope(TENANT, USER, namespace="default", thread_id="default")
    memory_id = repo.record_memory(scope, content="private note", kind="note")["memory_id"]
    other_key = _seed_key(conn, tenant="user_b", user="user_b")

    code, stdout, stderr = _run(capsys, ["forget", memory_id, "--api-key", other_key])

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"
    # Owner's memory is untouched.
    assert [r["content"] for r in repo.recall_memories(scope)] == ["private note"]


@requires_db
def test_remember_invalid_kind_prints_validation_envelope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["remember", "x", "--kind", "bogus", "--api-key", api_key]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "kind"


# --------------------------------------------------------------------------- #
# Postgres-native key bootstrap — `keys mint/list/revoke --local`              #
# --------------------------------------------------------------------------- #

_LOCAL_IDENTITY = "u_cli_local_test"


def _delete_key_row(key_id: str) -> None:
    """Remove a committed bootstrap key row (test hygiene for --local tests)."""
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    try:
        with eng.begin() as c:
            c.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE id = :kid"),
                {"kid": key_id},
            )
    finally:
        eng.dispose()


@requires_db
def test_keys_mint_local_mints_key_that_works_for_am_recall(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Postgres-native bootstrap: `keys mint --local` writes a real row over
    AGENTS_MEMORY_DSN and the printed key authenticates `am recall` against the
    same DSN — no orchestrator, no Supabase."""
    key_id: str | None = None
    try:
        code, stdout, stderr = _run(
            capsys,
            ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY,
             "--label", "cli-test", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        key_id = body["key_id"]
        minted = body["api_key"]
        assert minted.startswith("sk_am_")
        assert body["identity"] == _LOCAL_IDENTITY

        # The same key resolves to tenant=user=sub=identity (provisioned-key
        # identity semantics) and drives a real repo-backed command.
        repo = MemoryRepo.from_env()
        try:
            ident = cli.KeyResolver(repo).resolve(minted)
        finally:
            repo.dispose()
        assert ident.tenant == _LOCAL_IDENTITY
        assert ident.user == _LOCAL_IDENTITY

        code, _stdout, stderr = _run(
            capsys, ["recall", "--cross-scope", "--json", "--api-key", minted]
        )
        assert code == 0, stderr
    finally:
        if key_id is not None:
            _delete_key_row(key_id)


@requires_db
def test_keys_local_list_and_revoke_roundtrip(
    capsys: pytest.CaptureFixture[str],
) -> None:
    key_id: str | None = None
    minted: str | None = None
    try:
        code, stdout, stderr = _run(
            capsys,
            ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY, "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        key_id, minted = body["key_id"], body["api_key"]

        code, stdout, stderr = _run(
            capsys,
            ["keys", "list", "--local", "--identity", _LOCAL_IDENTITY, "--json"],
        )
        assert code == 0, stderr
        rows = json.loads(stdout)
        assert [row["key_id"] for row in rows] == [key_id]
        assert rows[0]["status"] == "active"

        code, _stdout, stderr = _run(
            capsys,
            ["keys", "revoke", "--local", "--identity", _LOCAL_IDENTITY,
             "--key-id", key_id],
        )
        assert code == 0, stderr

        code, stdout, stderr = _run(
            capsys,
            ["keys", "list", "--local", "--identity", _LOCAL_IDENTITY, "--json"],
        )
        assert code == 0, stderr
        assert json.loads(stdout) == []

        # The revoked key no longer authenticates.
        code, _stdout, stderr = _run(
            capsys, ["recall", "--cross-scope", "--json", "--api-key", minted]
        )
        assert code == 2
        assert _stderr_error(stderr)["details"]["reason"] == "revoked"

        # Re-revoking collapses to NOT_FOUND.
        code, _stdout, stderr = _run(
            capsys,
            ["keys", "revoke", "--local", "--identity", _LOCAL_IDENTITY,
             "--key-id", key_id],
        )
        assert code == 3
        assert _stderr_error(stderr)["code"] == "NOT_FOUND"
    finally:
        if key_id is not None:
            _delete_key_row(key_id)


@requires_db
@pytest.mark.parametrize(
    "identity",
    ["", "   ", "bad charset!", "-lead-dash-invalid", "x" * 129],
    ids=["empty", "blank", "charset", "leading-dash", "too-long"],
)
def test_keys_local_validates_identity_format(
    capsys: pytest.CaptureFixture[str],
    identity: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["keys", "mint", "--local", f"--identity={identity}", "--json"]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "identity"


def test_keys_mint_requires_local_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Orchestrator-based mint does not exist; the verb is local-only by design."""
    code, stdout, stderr = _run(
        capsys, ["keys", "mint", "--identity", _LOCAL_IDENTITY]
    )

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "VALIDATION_ERROR"


def test_keys_local_requires_identity(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(capsys, ["keys", "list", "--local"])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "identity"


def test_keys_local_store_unavailable_when_dsn_unset(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def _raise(_env: str):
        raise RuntimeError(f"{_env} is not set (checked environment and secrets.env).")

    monkeypatch.setattr(cli.local, "resolve_dsn", _raise)

    code, stdout, stderr = _run(
        capsys, ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY]
    )

    assert code == 4
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "STORE_UNAVAILABLE"


@requires_db
def test_keys_mint_local_key_limit_maps_to_conflict(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from extensions.memory import keymint

    def _boom(*_a, **_k):
        raise keymint.KeyLimitExceeded("user already has 10 active keys (cap 10)")

    monkeypatch.setattr(keymint, "mint_key", _boom)

    code, stdout, stderr = _run(
        capsys, ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "CONFLICT"


# --------------------------------------------------------------------------- #
# Team admin (M1 stream E) — `am teams *` + `keys mint --team`                 #
# --------------------------------------------------------------------------- #
#
# The `teams` local verbs and `keys mint --team` are local-DSN admin/bootstrap verbs:
# they COMMIT to the real store over AGENTS_MEMORY_DSN (that is the point of the
# admin surface), so every test deletes its team rows (memberships, team keys,
# team) in a finally block, mirroring the --local key tests above.


def _delete_team_rows(tenant: str) -> None:
    """Remove a committed team fixture: memberships, its key rows, the team."""
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    try:
        with eng.begin() as c:
            c.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                {"t": tenant},
            )
            # The 0006 audit trigger fires on membership DELETEs (and on the
            # team delete's CASCADE), rewriting event rows — so the audit
            # cleanup runs LAST, after nothing can fire the trigger again.
            c.execute(
                sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
                {"t": tenant},
            )
    finally:
        eng.dispose()


# The fixed peers the team tests add; members need an account (0014).
_CLI_PEERS = ("u_cli_team_peer", "u_cli_audit_peer", "u_cli_ret_peer")


def _ensure_peer_accounts() -> None:
    """Commit pending accounts for :data:`_CLI_PEERS` (idempotent; the CLI uses its own connection)."""
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    try:
        with eng.begin() as c:
            for user in _CLI_PEERS:
                accounts.ensure_pending(c, user)
    finally:
        eng.dispose()


def _create_team(capsys: pytest.CaptureFixture[str], *, name: str,
                 created_by: str = _LOCAL_IDENTITY) -> str:
    """Run `am teams create --local` and return the minted team id."""
    _ensure_peer_accounts()
    code, stdout, stderr = _run(
        capsys,
        ["teams", "create", "--local", "--name", name,
         "--created-by", created_by, "--json"],
    )
    assert code == 0, stderr
    body = json.loads(stdout)
    assert teams.TEAM_ID_RE.match(body["team"])
    assert body["created_by"] == created_by
    return body["team"]


@requires_db
def test_teams_create_local_commits_team_and_owner_membership(
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Wedge Crew")

        # The CLI commits over its own connection; this fixture connection
        # (READ COMMITTED) sees the row the moment it is committed.
        row = conn.execute(
            sa.text(
                "SELECT display_name, created_by FROM agents_memory.teams "
                "WHERE tenant = :t"
            ),
            {"t": tenant},
        ).one()
        assert row.display_name == "Wedge Crew"
        assert row.created_by == _LOCAL_IDENTITY

        membership = conn.execute(
            sa.text(
                """
                SELECT role FROM agents_memory.memberships
                WHERE tenant = :t AND user_id = :u
                """
            ),
            {"t": tenant, "u": _LOCAL_IDENTITY},
        ).one()
        assert membership.role == "owner"
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_teams_create_human_output_prints_team_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant: str | None = None
    try:
        code, stdout, stderr = _run(
            capsys,
            ["teams", "create", "--local", "--name", "Human Crew",
             "--created-by", _LOCAL_IDENTITY],
        )
        assert code == 0, stderr
        # The team id is printed so operators can script add-member next;
        # capture it before the display-text assertions so the finally block
        # can always clean up.
        match = _TEAM_ID_SEARCH.search(stdout)
        assert match, stdout
        tenant = match.group(0)
        assert teams.TEAM_ID_RE.match(tenant)
        assert "Human Crew" in stdout
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
@pytest.mark.parametrize(
    ("extra", "field"),
    [
        (["--local"], "name"),  # --name missing
        (["--local", "--name", "X"], "created_by"),  # actor missing
        (["--local", "--name", "X", "--created-by", "bad charset!"], "created_by"),
    ],
    ids=["no-name", "no-created-by", "bad-created-by"],
)
def test_teams_create_validates_flags(
    capsys: pytest.CaptureFixture[str],
    extra: list[str],
    field: str,
) -> None:
    code, stdout, stderr = _run(capsys, ["teams", "create", *extra, "--json"])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == field


@requires_db
def test_teams_list_local_shows_teams_with_member_counts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenants: list[str] = []
    try:
        solo = _create_team(capsys, name="Solo Team")
        pair = _create_team(capsys, name="Pair Team")
        tenants = [solo, pair]
        code, stdout, stderr = _run(
            capsys,
            ["teams", "add-member", pair, "--user", "u_cli_team_peer",
             "--created-by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr

        code, stdout, stderr = _run(
            capsys, ["teams", "list", "--local", "--json"]
        )
        assert code == 0, stderr
        rows = {row["tenant"]: row for row in json.loads(stdout)}
        assert rows[solo]["member_count"] == 1
        assert rows[solo]["display_name"] == "Solo Team"
        assert rows[pair]["member_count"] == 2
        assert rows[pair]["created_at"]
    finally:
        for tenant in tenants:
            _delete_team_rows(tenant)


@requires_db
def test_teams_members_local_lists_roles(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Member Team")
        code, stdout, stderr = _run(
            capsys,
            ["teams", "add-member", tenant, "--user", "u_cli_team_peer",
             "--role", "owner", "--created-by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr

        code, stdout, stderr = _run(
            capsys, ["teams", "members", tenant, "--local", "--json"]
        )
        assert code == 0, stderr
        rows = json.loads(stdout)
        assert [(row["user_id"], row["role"]) for row in rows] == [
            (_LOCAL_IDENTITY, "owner"),
            ("u_cli_team_peer", "owner"),
        ]

        # Human-readable output carries the same facts.
        code, stdout, stderr = _run(
            capsys, ["teams", "members", tenant, "--local"]
        )
        assert code == 0, stderr
        assert "u_cli_team_peer" in stdout
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
@pytest.mark.parametrize(
    ("team", "expected"),
    [
        (f"team_{'0' * 32}", "NOT_FOUND"),  # well-formed but unknown team
        ("not-a-team", "VALIDATION_ERROR"),  # malformed team id
    ],
    ids=["unknown", "malformed"],
)
def test_teams_members_rejects_unknown_or_malformed_team(
    capsys: pytest.CaptureFixture[str],
    team: str,
    expected: str,
) -> None:
    code, stdout, stderr = _run(
        capsys, ["teams", "members", team, "--local", "--json"]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == expected
    if expected == "VALIDATION_ERROR":
        assert err["details"]["field"] == "team"


@requires_db
def test_teams_add_member_unknown_team_is_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["teams", "add-member", f"team_{'0' * 32}", "--user", "u_cli_team_peer",
         "--created-by", _LOCAL_IDENTITY, "--local", "--json"],
    )

    assert code == 3
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "NOT_FOUND"


@requires_db
def test_teams_add_member_duplicate_is_conflict(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Dup Team")
        argv = [
            "teams", "add-member", tenant, "--user", "u_cli_team_peer",
            "--created-by", _LOCAL_IDENTITY, "--local", "--json",
        ]
        code, _stdout, stderr = _run(capsys, argv)
        assert code == 0, stderr

        code, stdout, stderr = _run(capsys, argv)

        assert code == 3
        assert stdout == ""
        assert _stderr_error(stderr)["code"] == "CONFLICT"
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_teams_remove_member_happy_path(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Leave Team")
        code, _stdout, stderr = _run(
            capsys,
            ["teams", "add-member", tenant, "--user", "u_cli_team_peer",
             "--created-by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr

        code, _stdout, stderr = _run(
            capsys,
            ["teams", "remove-member", tenant, "--user", "u_cli_team_peer",
             "--removed-by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr

        code, stdout, stderr = _run(
            capsys, ["teams", "members", tenant, "--local", "--json"]
        )
        assert code == 0, stderr
        assert [row["user_id"] for row in json.loads(stdout)] == [_LOCAL_IDENTITY]
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_teams_remove_last_owner_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T12: the membership write path refuses to delete the team's last owner."""
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Last Owner Team")

        code, stdout, stderr = _run(
            capsys,
            ["teams", "remove-member", tenant, "--user", _LOCAL_IDENTITY,
             "--removed-by", _LOCAL_IDENTITY, "--local", "--json"],
        )

        assert code == 3
        assert stdout == ""
        err = _stderr_error(stderr)
        assert err["code"] == "CONFLICT"
        assert err["details"]["user_id"] == _LOCAL_IDENTITY  # catalog text; the row names who

        # The guard runs inside the same transaction: the owner row survives.
        code, stdout, stderr = _run(
            capsys, ["teams", "members", tenant, "--local", "--json"]
        )
        assert code == 0, stderr
        assert [row["user_id"] for row in json.loads(stdout)] == [_LOCAL_IDENTITY]
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_teams_remove_unknown_member_is_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Ghost Team")

        code, stdout, stderr = _run(
            capsys,
            ["teams", "remove-member", tenant, "--user", "u_cli_team_peer",
             "--removed-by", _LOCAL_IDENTITY, "--local", "--json"],
        )

        assert code == 3
        assert stdout == ""
        assert _stderr_error(stderr)["code"] == "NOT_FOUND"
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_teams_remove_member_requires_removed_by(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["teams", "remove-member", f"team_{'0' * 32}", "--user", "u_cli_team_peer",
         "--local", "--json"],
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "removed_by"


@requires_db
def test_teams_verbs_leave_correct_audit_events(
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
) -> None:
    """The committed `am teams *` mutations each leave exactly one event row.

    The CLI commits over its own connection; this fixture connection (READ
    COMMITTED) sees committed rows. Assertions are scoped by (tenant,
    subject, action) — team ids are minted per run so no other test's rows
    can collide.
    """
    creator, peer, operator = "u_cli_audit_creator", "u_cli_audit_peer", "u_cli_audit_operator"
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Audit Team", created_by=creator)

        grant = conn.execute(
            sa.text(
                """
                SELECT actor_sub, role, old_role
                FROM agents_memory.membership_events
                WHERE tenant = :t AND subject_sub = :u AND action = 'grant'
                """
            ),
            {"t": tenant, "u": creator},
        ).all()
        assert len(grant) == 1
        assert grant[0].actor_sub == creator
        assert grant[0].role == "owner"
        assert grant[0].old_role is None

        code, _stdout, stderr = _run(
            capsys,
            ["teams", "add-member", tenant, "--user", peer,
             "--created-by", creator, "--local", "--json"],
        )
        assert code == 0, stderr
        grant = conn.execute(
            sa.text(
                """
                SELECT actor_sub, role, old_role
                FROM agents_memory.membership_events
                WHERE tenant = :t AND subject_sub = :u AND action = 'grant'
                """
            ),
            {"t": tenant, "u": peer},
        ).all()
        assert len(grant) == 1
        assert grant[0].actor_sub == creator
        assert grant[0].role == "member"

        code, _stdout, stderr = _run(
            capsys,
            ["teams", "remove-member", tenant, "--user", peer,
             "--removed-by", operator, "--local", "--json"],
        )
        assert code == 0, stderr
        revoke = conn.execute(
            sa.text(
                """
                SELECT actor_sub, role, old_role
                FROM agents_memory.membership_events
                WHERE tenant = :t AND subject_sub = :u AND action = 'revoke'
                """
            ),
            {"t": tenant, "u": peer},
        ).all()
        assert len(revoke) == 1
        assert revoke[0].actor_sub == operator
        assert revoke[0].role == "member"
        assert revoke[0].old_role == "member"
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@pytest.mark.parametrize("verb", [["list"], ["members", f"team_{'0' * 32}"]])
def test_teams_remote_verbs_require_saved_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
    verb: list[str],
) -> None:
    monkeypatch.setenv(cli.CREDENTIALS_PATH_ENV, str(tmp_path / "no-credentials.json"))
    code, stdout, stderr = _run(capsys, ["teams", *verb, "--json"])

    assert code == 2
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "UNAUTHORIZED"


@requires_db
def test_keys_mint_team_without_membership_is_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T2: a non-member (or an unknown team) gets the resolver's closed
    NOT_FOUND envelope — never a team-existence signal."""
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Closed Mint Team",
                              created_by="u_cli_team_creator")

        code, stdout, stderr = _run(
            capsys,
            ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY,
             "--team", tenant, "--json"],
        )

        assert code == 3
        assert stdout == ""
        err = _stderr_error(stderr)
        assert err["code"] == "WORKSPACE_NOT_AVAILABLE"
        assert err["message"] == "This workspace is not available to this credential."
    finally:
        if tenant is not None:
            _delete_team_rows(tenant)


@requires_db
def test_keys_mint_team_malformed_id_is_validation_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY,
         "--team", "not-a-team", "--json"],
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "team"


@requires_db
def test_keys_mint_team_with_membership_mints_resolving_team_key(
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
) -> None:
    """The team key resolves to Identity(tenant=team, user=member) and the row
    carries tenant_origin='team' (design §4.3)."""
    key_id: str | None = None
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Mint Key Team")

        code, stdout, stderr = _run(
            capsys,
            ["keys", "mint", "--local", "--identity", _LOCAL_IDENTITY,
             "--team", tenant, "--label", "cli-team-test", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        key_id = body["key_id"]
        minted = body["api_key"]
        assert minted.startswith("sk_am_")
        assert body["team"] == tenant
        assert body["identity"] == _LOCAL_IDENTITY

        # The minted key authenticates and resolves to the team scope.
        repo = MemoryRepo.from_env()
        try:
            ident = cli.KeyResolver(repo).resolve(minted)
        finally:
            repo.dispose()
        assert ident.tenant == tenant
        assert ident.user == _LOCAL_IDENTITY

        row = conn.execute(
            sa.text(
                """
                SELECT tenant, user_id, sub, tenant_origin, status
                FROM agents_memory.api_keys WHERE id = :kid
                """
            ),
            {"kid": key_id},
        ).one()
        assert row.tenant == tenant
        assert row.user_id == _LOCAL_IDENTITY
        assert row.sub == _LOCAL_IDENTITY
        assert row.tenant_origin == "team"
        assert row.status == "active"
    finally:
        if key_id is not None:
            _delete_key_row(key_id)
        if tenant is not None:
            _delete_team_rows(tenant)


# --------------------------------------------------------------------------- #
# M3 — `--team <id>` client-side key selection (design §3, §6)                 #
# --------------------------------------------------------------------------- #
#
# `--team` selects among locally configured keys: the CLI presents the key
# stored in the team-key keyring for that team id and calls the server with
# it — no wire change. These tests point the keyring at a temp file via
# $AGENTS_MEMORY_TEAM_KEYRING and seed the matching server-side rows (team,
# membership, hashed key) on the rolled-back fixture connection.


@pytest.fixture
def team_keyring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the team-key keyring at a temp file; return it for writing entries."""
    path = tmp_path / "team_keys.json"
    monkeypatch.setenv(cli.TEAM_KEYRING_PATH_ENV, str(path))
    return path


def _seed_team(conn: sa.Connection, *, member: str) -> str:
    """Team + owner membership rows (uncommitted; the conn fixture rolls back)."""
    team = f"team_{uuid.uuid4().hex}"
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
            "VALUES (:t, 'Keyring Team', :c)"
        ),
        {"t": team, "c": USER},
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
            "VALUES (:t, :u, 'owner', :c)"
        ),
        {"t": team, "u": member, "c": USER},
    )
    return team


@requires_db
def test_team_flag_investigations_selects_configured_team_key(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    team_keyring: Path,
) -> None:
    member = f"u_{uuid.uuid4().hex[:12]}"
    team = _seed_team(conn, member=member)
    team_key = _seed_key(conn, tenant=team, user=member)
    team_keyring.write_text(json.dumps({team: team_key}))
    inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(team, member, namespace="investigation", thread_id=inv, shared=True),
        title="Keyring team case",
    )

    code, stdout, stderr = _run(capsys, ["investigations", "--team", team, "--json"])

    assert code == 0, stderr
    rows = json.loads(stdout)
    assert [row["id"] for row in rows] == [inv]
    assert rows[0]["title"] == "Keyring team case"


@requires_db
def test_team_flag_remember_writes_into_team_scope(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
    repo: MemoryRepo,
    team_keyring: Path,
) -> None:
    member = f"u_{uuid.uuid4().hex[:12]}"
    team = _seed_team(conn, member=member)
    team_key = _seed_key(conn, tenant=team, user=member)
    team_keyring.write_text(json.dumps({team: team_key}))

    code, stdout, stderr = _run(
        capsys, ["remember", "team decision", "--team", team, "--json"]
    )

    assert code == 0, stderr
    body = json.loads(stdout)
    assert body["namespace"] == "default"
    rows = repo.recall_memories(
        Scope(team, member, namespace="default", thread_id="default", shared=True)
    )
    assert [row["content"] for row in rows] == ["team decision"]


@requires_db
def test_team_flag_absent_keeps_default_key_resolution(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    repo: MemoryRepo,
    api_key: str,
    team_keyring: Path,
) -> None:
    """Without --team the keyring is not consulted at all: --api-key (then env)
    still drives the verb, byte-identical to before the flag existed."""
    inv = str(uuid.uuid4())
    repo.start_investigation(
        Scope(TENANT, USER, namespace="investigation", thread_id=inv), title="Personal case"
    )
    team_keyring.write_text(json.dumps({f"team_{uuid.uuid4().hex}": "sk_am_not_used"}))

    code, stdout, stderr = _run(capsys, ["investigations", "--json", "--api-key", api_key])

    assert code == 0, stderr
    assert [row["id"] for row in json.loads(stdout)] == [inv]


@requires_db
def test_team_flag_unknown_team_in_keyring_is_not_found(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    team_keyring: Path,
) -> None:
    team = f"team_{uuid.uuid4().hex}"
    team_keyring.write_text(json.dumps({f"team_{uuid.uuid4().hex}": "sk_am_other"}))

    code, stdout, stderr = _run(capsys, ["investigations", "--team", team, "--json"])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "NOT_FOUND"
    assert err["details"]["team"] == team


@requires_db
def test_team_flag_missing_keyring_file_is_not_found(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(cli.TEAM_KEYRING_PATH_ENV, str(tmp_path / "no_such_file.json"))
    team = f"team_{uuid.uuid4().hex}"

    code, stdout, stderr = _run(capsys, ["investigations", "--team", team, "--json"])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "NOT_FOUND"
    assert err["details"]["team"] == team


@requires_db
def test_team_flag_malformed_team_id_is_validation_error(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(capsys, ["investigations", "--team", "not-a-team"])

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "team"


@requires_db
def test_team_flag_conflicts_with_api_key_flag(
    bind_cli_repo: None,
    capsys: pytest.CaptureFixture[str],
    api_key: str,
    team_keyring: Path,
) -> None:
    team = f"team_{uuid.uuid4().hex}"
    team_keyring.write_text(json.dumps({team: api_key}))

    code, stdout, stderr = _run(
        capsys, ["investigations", "--team", team, "--api-key", api_key]
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "team"


# --------------------------------------------------------------------------- #
# Team retention (M6) — `am teams retention set|enforce`                        #
# --------------------------------------------------------------------------- #
#
# The retention verbs support the authenticated remote API and a local-DSN
# fallback. These tests exercise the local path, which COMMITs to the real
# store; every test therefore deletes its rows in a finally block. Enforce
# additionally needs COMMITTED memory rows to purge — the seeds below commit
# directly, mirroring record_memory's ledger-event + projection pair.


class _RecordingRetentionIndex:
    """Stand-in for the RagflowIndex delete seam (is_noop=False), like the
    purge stubs in test_server_forget_purge.py."""

    is_noop = False

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        self.calls.append({"tenant": tenant, "event_id": event_id})
        return True

    def list_corpus_documents(self, tenant: str) -> dict:
        return {"dataset_id": "ds_stub", "documents": []}

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        return True


def _patch_index(monkeypatch: pytest.MonkeyPatch, stub: _RecordingRetentionIndex) -> None:
    """Point the CLI's RagflowIndex.from_env() at the recording stub."""

    class _FakeRagflowIndex:
        @staticmethod
        def from_env(**_kwargs: object) -> _RecordingRetentionIndex:
            return stub

    monkeypatch.setattr(cli.local, "RagflowIndex", _FakeRagflowIndex)


def _seed_expired_team_memory(
    engine: sa.Engine, *, tenant: str, user_id: str, age_days: int = 90
) -> dict:
    """Commit one expired team memory directly (record_memory's two rows).

    The enforce verb commits over its own engine, so its purge targets must be
    committed too — unlike the rolled-back repo fixtures.
    """
    memory_id, event_id, investigation_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    created = datetime.now(UTC) - timedelta(days=age_days)
    with engine.begin() as c:
        c.execute(
            sa.text(
                """
                INSERT INTO agents_memory.investigation_events
                    (id, investigation_id, tenant, user_id, verb, event_version, payload)
                VALUES (:event_id, :investigation_id, :tenant, :user_id,
                        'memory_recorded', 1, '{}'::jsonb)
                """
            ),
            {
                "event_id": str(event_id),
                "investigation_id": str(investigation_id),
                "tenant": tenant,
                "user_id": user_id,
            },
        )
        c.execute(
            sa.text(
                """
                INSERT INTO agents_memory.memories
                    (id, tenant, user_id, investigation_id, namespace, thread_id,
                     kind, content, tags, event_id, status, created_at, updated_at)
                VALUES (:memory_id, :tenant, :user_id, :investigation_id,
                        'default', 'retention-cli', 'note', 'expired team memory',
                        '{}'::jsonb, :event_id, 'active', :created, :created)
                """
            ),
            {
                "memory_id": str(memory_id),
                "tenant": tenant,
                "user_id": user_id,
                "investigation_id": str(investigation_id),
                "event_id": str(event_id),
                "created": created,
            },
        )
    return {"memory_id": str(memory_id), "event_id": str(event_id)}


def _delete_team_retention_rows(tenant: str) -> None:
    """Remove committed retention fixtures for one team.

    Mirrors ``_delete_team_rows``, extended for the enforce tests: the seeded
    memories/events (and the run's audit events) go first, the policy row
    BEFORE teams (the 0008 FK), and membership_events LAST (the 0006 trigger
    rewrites it on membership/team deletes). claim_content is swept with the
    verbatim orphan guard from scripts/ci/smoke_live_stdio.py — the table has
    no tenant column, so only rows the sweep captured are candidates.
    """
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    try:
        with eng.begin() as c:
            content_ids = [
                row[0]
                for row in c.execute(
                    sa.text(
                        "SELECT content_id FROM agents_memory.memories "
                        "WHERE tenant = :t AND content_id IS NOT NULL"
                    ),
                    {"t": tenant},
                )
            ]
            c.execute(
                sa.text("DELETE FROM agents_memory.memories WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text(
                    "DELETE FROM agents_memory.investigation_events WHERE tenant = :t"
                ),
                {"t": tenant},
            )
            if content_ids:
                c.execute(
                    sa.text(
                        "DELETE FROM agents_memory.claim_content c "
                        "WHERE c.id = ANY(:ids) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                        "                WHERE p.content_id = c.id) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                        "                WHERE m.content_id = c.id)"
                    ),
                    {"ids": content_ids},
                )
            c.execute(
                sa.text(
                    "DELETE FROM agents_memory.team_policies WHERE tenant = :t"
                ),
                {"t": tenant},
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                {"t": tenant},
            )
            c.execute(
                sa.text(
                    "DELETE FROM agents_memory.membership_events WHERE tenant = :t"
                ),
                {"t": tenant},
            )
    finally:
        eng.dispose()


@requires_db
def test_teams_retention_set_local_happy_path(
    capsys: pytest.CaptureFixture[str],
    conn: sa.Connection,
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Retention Set Team")
        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "set", tenant, "--days", "30",
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        assert body == {
            "team": tenant,
            "retention_days": 30,
            "document_retention_days": None,
            "set_by": _LOCAL_IDENTITY,
        }

        # The CLI commits over its own connection; this fixture connection
        # (READ COMMITTED) sees the policy row.
        row = conn.execute(
            sa.text(
                """
                SELECT retention_days, set_by
                FROM agents_memory.team_policies WHERE tenant = :t
                """
            ),
            {"t": tenant},
        ).one()
        assert row.retention_days == 30
        assert row.set_by == _LOCAL_IDENTITY
    finally:
        if tenant is not None:
            _delete_team_retention_rows(tenant)


@requires_db
def test_teams_retention_set_owner_gate_is_closed_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T2: a non-owner member, an outsider, and an unknown team all get the
    SAME closed NOT_FOUND envelope — never a team-existence signal."""
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Retention Gate Team")
        code, _stdout, stderr = _run(
            capsys,
            ["teams", "add-member", tenant, "--user", "u_cli_ret_peer",
             "--created-by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr

        envelopes = []
        for actor in ("u_cli_ret_peer", "u_cli_ret_outsider"):
            code, stdout, stderr = _run(
                capsys,
                ["teams", "retention", "set", tenant, "--days", "30",
                 "--by", actor, "--local", "--json"],
            )
            assert code == 3
            assert stdout == ""
            envelopes.append(_stderr_error(stderr))

        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "set", f"team_{'0' * 32}", "--days", "30",
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 3
        assert stdout == ""
        envelopes.append(_stderr_error(stderr))

        assert {e["code"] for e in envelopes} == {"WORKSPACE_NOT_AVAILABLE"}
        assert len({e["message"] for e in envelopes}) == 1
    finally:
        if tenant is not None:
            _delete_team_retention_rows(tenant)


@requires_db
@pytest.mark.parametrize(
    ("extra", "expected_code", "field"),
    [
        (["--local", "--by", _LOCAL_IDENTITY], "VALIDATION_ERROR", "days"),
        (["--local", "--by", _LOCAL_IDENTITY, "--days", "0"], "VALIDATION_ERROR", "days"),
        (["--local", "--by", _LOCAL_IDENTITY, "--days", "-1"], "VALIDATION_ERROR", "days"),
        (["--local", "--days", "30"], "VALIDATION_ERROR", "by"),
    ],
    ids=["no-days", "zero-days", "negative-days", "no-by"],
)
def test_teams_retention_set_validates_flags(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    extra: list[str],
    expected_code: str,
    field: str,
) -> None:
    monkeypatch.setenv(cli.CREDENTIALS_PATH_ENV, str(tmp_path / "no-credentials.json"))
    code, stdout, stderr = _run(
        capsys,
        ["teams", "retention", "set", f"team_{'0' * 32}", *extra, "--json"],
    )

    assert code == (2 if expected_code == "UNAUTHORIZED" else 3)
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == expected_code
    if field is not None:
        assert err["details"]["field"] == field


@pytest.mark.parametrize(
    "args",
    [
        ["set", f"team_{'0' * 32}", "--days", "30"],
        ["enforce", f"team_{'0' * 32}"],
    ],
    ids=["set", "enforce"],
)
def test_team_retention_remote_requires_saved_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    monkeypatch.setenv(cli.CREDENTIALS_PATH_ENV, str(tmp_path / "no-credentials.json"))
    code, stdout, stderr = _run(capsys, ["teams", "retention", *args, "--json"])
    assert code == 2
    assert stdout == ""
    assert _stderr_error(stderr)["code"] == "UNAUTHORIZED"


def test_team_retention_remote_rejects_caller_supplied_audit_actor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(cli.CREDENTIALS_PATH_ENV, str(tmp_path / "no-credentials.json"))
    code, stdout, stderr = _run(
        capsys,
        ["teams", "retention", "enforce", f"team_{'0' * 32}", "--by", "operator", "--json"],
    )
    assert code == 3
    assert stdout == ""
    error = _stderr_error(stderr)
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["field"] == "by"


@requires_db
def test_teams_retention_set_rejects_malformed_team(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["teams", "retention", "set", "not-a-team", "--days", "30",
         "--by", _LOCAL_IDENTITY, "--local", "--json"],
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "team"


@requires_db
def test_teams_retention_enforce_purges_and_reports(
    capsys: pytest.CaptureFixture[str],
    engine: sa.Engine,
    conn: sa.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Retention Enforce Team")
        code, _stdout, stderr = _run(
            capsys,
            ["teams", "retention", "set", tenant, "--days", "30",
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        seeded = _seed_expired_team_memory(
            engine, tenant=tenant, user_id=_LOCAL_IDENTITY
        )
        stub = _RecordingRetentionIndex()
        _patch_index(monkeypatch, stub)

        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "enforce", tenant,
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        assert body["team"] == tenant
        assert body["actor"] == _LOCAL_IDENTITY
        assert body["retention_days"] == 30
        assert body["purged"] == 1
        assert body["index_failures"] == 0
        assert body["batches"] == 1
        assert body["index_noop"] is False

        # The index copy was purged under (team, record event_id) ...
        assert stub.calls == [{"tenant": tenant, "event_id": seeded["event_id"]}]
        # ... the store row is hard-deleted, the ledger row remains, and the
        # purge itself is audited with the replay-safe idempotency key.
        assert conn.execute(
            sa.text("SELECT 1 FROM agents_memory.memories WHERE id = :id"),
            {"id": seeded["memory_id"]},
        ).first() is None
        assert conn.execute(
            sa.text(
                "SELECT 1 FROM agents_memory.investigation_events "
                "WHERE id = :id"
            ),
            {"id": seeded["event_id"]},
        ).first() is not None
        audit = conn.execute(
            sa.text(
                """
                SELECT payload, idempotency_key
                FROM agents_memory.investigation_events
                WHERE tenant = :t AND verb = 'memory_retention_purged'
                """
            ),
            {"t": tenant},
        ).one()
        assert audit.idempotency_key == f"retention:{seeded['memory_id']}"
        assert audit.payload == {
            "memory_id": seeded["memory_id"],
            "event_id": seeded["event_id"],
        }
    finally:
        if tenant is not None:
            _delete_team_retention_rows(tenant)


@requires_db
def test_teams_retention_enforce_without_policy_is_noop(
    capsys: pytest.CaptureFixture[str],
    engine: sa.Engine,
    conn: sa.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Retention Noop Team")
        seeded = _seed_expired_team_memory(
            engine, tenant=tenant, user_id=_LOCAL_IDENTITY
        )
        stub = _RecordingRetentionIndex()
        _patch_index(monkeypatch, stub)

        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "enforce", tenant,
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        assert body["retention_days"] is None
        assert body["purged"] == 0
        assert body["index_failures"] == 0
        assert body["batches"] == 0
        assert stub.calls == []
        # Nothing purged, nothing audited.
        assert conn.execute(
            sa.text("SELECT 1 FROM agents_memory.memories WHERE id = :id"),
            {"id": seeded["memory_id"]},
        ).first() is not None
    finally:
        if tenant is not None:
            _delete_team_retention_rows(tenant)


@requires_db
def test_teams_retention_enforce_unconfigured_index_degrades_honestly(
    capsys: pytest.CaptureFixture[str],
    engine: sa.Engine,
    conn: sa.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No RAGFLOW_API_KEY: the purge is SKIPPED (the store keeps the row so
    the next run can retry), the summary reports the failure honestly, and
    the human output carries the ragflow_not_configured warning — the same
    honesty contract as the forget verb's index purge."""
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    tenant: str | None = None
    try:
        tenant = _create_team(capsys, name="Retention Degraded Team")
        code, _stdout, stderr = _run(
            capsys,
            ["teams", "retention", "set", tenant, "--days", "30",
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        seeded = _seed_expired_team_memory(
            engine, tenant=tenant, user_id=_LOCAL_IDENTITY
        )

        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "enforce", tenant,
             "--by", _LOCAL_IDENTITY, "--local", "--json"],
        )
        assert code == 0, stderr
        body = json.loads(stdout)
        assert body["purged"] == 0
        assert body["index_failures"] == 1
        assert body["index_noop"] is True

        # The store row survives for a later retry; nothing was purged.
        assert conn.execute(
            sa.text("SELECT 1 FROM agents_memory.memories WHERE id = :id"),
            {"id": seeded["memory_id"]},
        ).first() is not None

        # Human output reports the degradation, never a silent all-good.
        code, stdout, stderr = _run(
            capsys,
            ["teams", "retention", "enforce", tenant,
             "--by", _LOCAL_IDENTITY, "--local"],
        )
        assert code == 0, stderr
        assert "ragflow_not_configured" in stdout
    finally:
        if tenant is not None:
            _delete_team_retention_rows(tenant)


@requires_db
@pytest.mark.parametrize(
    ("extra", "field", "expected_code"),
    [
        (["--local"], "by", "VALIDATION_ERROR"),  # local operator missing
    ],
    ids=["no-by"],
)
def test_teams_retention_enforce_validates_flags(
    capsys: pytest.CaptureFixture[str],
    extra: list[str],
    field: str,
    expected_code: str,
) -> None:
    code, stdout, stderr = _run(
        capsys,
        ["teams", "retention", "enforce", f"team_{'0' * 32}", *extra, "--json"],
    )

    assert code == 3
    assert stdout == ""
    err = _stderr_error(stderr)
    assert err["code"] == expected_code
    assert err["details"]["field"] == field


def test_teams_retention_cli_uses_authenticated_remote_api_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    team = f"team_{'a' * 32}"
    calls: list[tuple[str, str, dict, str | None]] = []
    monkeypatch.setattr(
        cli.remote,
        "_load_credentials",
        lambda: {"orchestrator_url": "https://memory.example", "access_token": "qa-token"},
    )

    def fake_post(url: str, body: dict, *, bearer: str | None = None) -> dict:
        calls.append(("POST", url, body, bearer))
        if url.endswith("/enforce"):
            return {"team": team, "actor": "qa-owner", "retention_days": 30, "purged": 0}
        return {"team": team, "retention_days": body["days"], "set_by": "qa-owner"}

    monkeypatch.setattr(cli.remote, "_http_post", fake_post)

    assert cli.main(["teams", "retention", "set", team, "--days", "30", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "team": team,
        "retention_days": 30,
        "set_by": "qa-owner",
    }
    assert cli.main(["teams", "retention", "enforce", team, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["actor"] == "qa-owner"
    assert calls == [
        ("POST", f"https://memory.example/teams/{team}/retention", {"days": 30}, "qa-token"),
        ("POST", f"https://memory.example/teams/{team}/retention/enforce", {}, "qa-token"),
    ]


def test_teams_admin_cli_uses_authenticated_remote_api_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    team = f"team_{'b' * 32}"
    calls: list[tuple[str, str, dict | None, str | None]] = []
    monkeypatch.setattr(
        cli.remote,
        "_load_credentials",
        lambda: {"orchestrator_url": "https://memory.example", "access_token": "qa-token"},
    )

    def fake_post(url: str, body: dict, *, bearer: str | None = None) -> dict:
        calls.append(("POST", url, body, bearer))
        if url.endswith("/members"):
            return {"team": team, "user_id": body["user_id"], "role": body["role"]}
        return {"team": team, "display_name": body["display_name"], "created_by": "qa-owner"}

    def fake_get(url: str, *, bearer: str | None = None) -> dict:
        calls.append(("GET", url, None, bearer))
        if url.endswith("/members"):
            return {"members": [{"user_id": "qa-owner", "role": "owner", "created_by": "qa-owner", "created_at": None}]}
        return {"teams": [{"team_id": team, "display_name": "QA team", "role": "owner"}]}

    def fake_delete(url: str, *, bearer: str | None = None) -> dict:
        calls.append(("DELETE", url, None, bearer))
        return {}

    monkeypatch.setattr(cli.remote, "_http_post", fake_post)
    monkeypatch.setattr(cli.remote, "_http_get", fake_get)
    monkeypatch.setattr(cli.remote, "_http_delete", fake_delete)

    assert cli.main(["teams", "create", "--name", "QA team", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["created_by"] == "qa-owner"
    assert cli.main(["teams", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["team_id"] == team
    assert cli.main(["teams", "members", team, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["user_id"] == "qa-owner"
    assert cli.main(["teams", "add-member", team, "--user", "qa-member", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["team"] == team
    assert cli.main(["teams", "remove-member", team, "--user", "qa-member", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"tenant": team, "removed": "qa-member"}
    assert calls == [
        ("POST", "https://memory.example/teams", {"display_name": "QA team"}, "qa-token"),
        ("GET", "https://memory.example/teams", None, "qa-token"),
        ("GET", f"https://memory.example/teams/{team}/members", None, "qa-token"),
        ("POST", f"https://memory.example/teams/{team}/members", {"user_id": "qa-member", "role": "member"}, "qa-token"),
        ("DELETE", f"https://memory.example/teams/{team}/members/qa-member", None, "qa-token"),
    ]
