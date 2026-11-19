"""Tests for the MCP server's named key ring (M5, multi-key hosting).

A hosted MCP server fronts many keys, not one: an operator can keep a JSON
``{"alias": "sk_am_..."}`` map at ``$AGENTS_MEMORY_KEYRING`` so a client names
a key instead of pasting plaintext into every call. This module pins the
resolution contract and the failure shapes:

  * **resolution order** — an explicit ``api_key`` beats a ``key_alias``, and a
    ``key_alias`` beats the ``AGENTS_MEMORY_API_KEY`` env fallback. The choice
    happens inside ``_guard`` (the single choke point), never at the call site.
  * **unknown alias** — the closed ``NOT_FOUND`` envelope (the ownership-404
    shape), carrying the alias in ``details`` so a client can branch; never a
    traceback, never ``INTERNAL_ERROR``.
  * **keyring-unset parity** — with ``$AGENTS_MEMORY_KEYRING`` unset the
    default path is byte-identical to the single-key behavior: explicit key
    works, env fallback works, missing key is ``UNAUTHORIZED``.
  * **malformed keyring file** — invalid JSON (or a non ``str -> str`` object)
    is a closed ``VALIDATION_ERROR`` envelope, not a raw traceback.
  * **team keys via alias** — an alias bound to a team key runs the full
    shared-scope flow end-to-end, and a REMOVED member's alias still hits the
    membership exchange: the closed ``NOT_FOUND`` envelope, never a traceback.
  * **injection** — ``build_server(keyring=...)`` takes a ring directly
    (mirroring the repo/index injection pattern) and wins over the env file.

The seeding helpers below intentionally mirror ``test_server.py`` (same SQL,
same rolled-back recipe); each test module in this package stays self-contained.
"""

from __future__ import annotations

import inspect
import json
import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory import server as server_mod
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.keyring import KEYRING_PATH_ENV, Keyring
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import API_KEY_ENV, TOOL_ORDER, build_server

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Self-consistent identity (tenant == user), same convention as test_server.py.
TENANT = "u_keyring_test"
USER = TENANT


class _FakeRepo:
    """A stand-in repo so the server can be built without a live DSN."""


def _tool_names(mcp) -> list[str]:
    return [t.name for t in mcp._tool_manager.list_tools()]


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    if code is not None:
        return result["error"]["code"] == code
    return True


def _write_keyring(tmp_path, mapping) -> str:
    """Persist a keyring JSON file and return its path."""
    path = tmp_path / "keyring.json"
    path.write_text(json.dumps(mapping), encoding="utf-8")
    return str(path)


# --------------------------------------------------------------------------
# Keyring unit behavior — no DB, no server.
# --------------------------------------------------------------------------


def test_keyring_from_env_unset_is_empty(monkeypatch):
    monkeypatch.delenv(KEYRING_PATH_ENV, raising=False)
    ring = Keyring.from_env()
    with pytest.raises(MemoryError) as exc_info:
        ring.resolve("anything")
    assert exc_info.value.detail.code == MemoryErrorCode.NOT_FOUND


def test_keyring_from_env_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv(KEYRING_PATH_ENV, str(tmp_path / "no_such_file.json"))
    ring = Keyring.from_env()
    with pytest.raises(MemoryError) as exc_info:
        ring.resolve("anything")
    assert exc_info.value.detail.code == MemoryErrorCode.NOT_FOUND


def test_keyring_resolve_unknown_alias_raises_not_found():
    ring = Keyring({"alice": "sk_am_x"})
    with pytest.raises(MemoryError) as exc_info:
        ring.resolve("ghost")
    err = exc_info.value
    assert err.detail.code == MemoryErrorCode.NOT_FOUND
    assert err.detail.details == {"alias": "ghost"}


def test_keyring_malformed_json_raises_validation_error(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(MemoryError) as exc_info:
        Keyring.from_file(path)
    assert exc_info.value.detail.code == MemoryErrorCode.VALIDATION_ERROR


def test_keyring_non_string_map_raises_validation_error(tmp_path):
    path = tmp_path / "list.json"
    path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
    with pytest.raises(MemoryError) as exc_info:
        Keyring.from_file(path)
    assert exc_info.value.detail.code == MemoryErrorCode.VALIDATION_ERROR


def test_lazy_keyring_loads_on_first_use(tmp_path, monkeypatch):
    """The lazy ring must read the env var when resolve runs, not when built —
    so a server built before the operator exports the env still works."""
    monkeypatch.delenv(KEYRING_PATH_ENV, raising=False)
    ring = Keyring.lazy_from_env()
    path = _write_keyring(tmp_path, {"late": "sk_am_late"})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)
    assert ring.resolve("late") == "sk_am_late"


# --------------------------------------------------------------------------
# Tool surface — every one of the 20 tools exposes key_alias; order unchanged.
# --------------------------------------------------------------------------


def test_all_tools_expose_key_alias():
    mcp = build_server(repo=_FakeRepo())
    tools = mcp._tool_manager.list_tools()
    assert _tool_names(mcp) == list(TOOL_ORDER)
    assert len(tools) == len(TOOL_ORDER)
    for t in tools:
        params = inspect.signature(t.fn).parameters
        assert "key_alias" in params, f"{t.name} must accept key_alias"
        assert params["key_alias"].default is None


# --------------------------------------------------------------------------
# Startup visibility — main() names the credential source on stderr only.
# --------------------------------------------------------------------------


class _FakeMcp:
    """A stand-in server so main() returns without entering the stdio loop."""

    def run(self) -> None:  # pragma: no cover - the assertion is the stderr line
        pass


def _patch_main_env(monkeypatch):
    """Keep main() off the real DSN check and the blocking stdio loop."""
    monkeypatch.setattr(server_mod, "resolve_dsn", lambda _env: "postgresql://unused")
    monkeypatch.setattr(server_mod, "build_server", lambda: _FakeMcp())


def test_main_names_env_credential_source(monkeypatch, capsys):
    key = "sk_am_supersecretvalue"
    monkeypatch.setenv(API_KEY_ENV, key)
    _patch_main_env(monkeypatch)

    server_mod.main()

    captured = capsys.readouterr()
    assert "AGENTS_MEMORY_API_KEY env" in captured.err
    assert key not in captured.err
    assert key not in captured.out
    assert captured.out == ""  # stdout is the MCP stdio JSON-RPC stream


def test_main_names_no_env_credential_source(monkeypatch, capsys):
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    _patch_main_env(monkeypatch)

    server_mod.main()

    captured = capsys.readouterr()
    assert "no env key — per-call arguments only" in captured.err
    assert "AGENTS_MEMORY_API_KEY env" not in captured.err
    assert captured.out == ""


def test_main_empty_env_key_disables_fallback_message(monkeypatch, capsys):
    """An explicitly empty AGENTS_MEMORY_API_KEY= is falsy, so the env fallback
    is off and the startup line names the no-env-key source — the same rule
    _presented_key applies per call."""
    monkeypatch.setenv(API_KEY_ENV, "")
    _patch_main_env(monkeypatch)

    server_mod.main()

    captured = capsys.readouterr()
    assert "no env key — per-call arguments only" in captured.err
    assert "AGENTS_MEMORY_API_KEY env" not in captured.err
    assert captured.out == ""


# --------------------------------------------------------------------------
# DB-backed fixtures (rolled-back transaction; same recipe as test_server.py).
# --------------------------------------------------------------------------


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


@pytest.fixture
def api_key(conn: sa.Connection) -> str:
    """Mint an sk_am_ key for TENANT and return the plaintext (rolled back)."""
    plaintext, key_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": key_hash, "t": TENANT, "u": USER},
    )
    return plaintext


@pytest.fixture
def tools(repo: MemoryRepo) -> dict:
    """The registered tool callables, keyed by name (default lazy keyring)."""
    mcp = build_server(repo=repo)
    return {t.name: t.fn for t in mcp._tool_manager.list_tools()}


# Team seeding mirrors test_server.py lines 945-996 (the 0005 trigger-safe shape).
def _seed_team(conn: sa.Connection, tenant: str, display_name: str = "Team Test") -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.teams (tenant, display_name, created_by)
            VALUES (:t, :n, :c)
            """
        ),
        {"t": tenant, "n": display_name, "c": USER},
    )


def _seed_membership(
    conn: sa.Connection, tenant: str, user: str, role: str = "member"
) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)
            VALUES (:t, :u, :role, :c)
            """
        ),
        {"t": tenant, "u": user, "role": role, "c": USER},
    )


def _seed_team_key(conn: sa.Connection, tenant: str, user: str) -> str:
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


def _remove_membership(conn: sa.Connection, tenant: str, user: str) -> None:
    conn.execute(
        sa.text(
            """
            DELETE FROM agents_memory.memberships
            WHERE tenant = :t AND user_id = :u
            """
        ),
        {"t": tenant, "u": user},
    )


# --------------------------------------------------------------------------
# Resolution order through the MCP choke point.
# --------------------------------------------------------------------------


@requires_db
def test_explicit_api_key_beats_alias(tools, api_key, tmp_path, monkeypatch):
    """Whether the alias target is bogus (a) or the explicit key is bogus (b),
    the explicit api_key wins — the alias is never consulted."""
    bogus, _bogus_hash = generate_key()
    path = _write_keyring(tmp_path, {"alice": bogus})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    # (a) explicit valid, alias -> unknown key: succeeds.
    res = tools["remember"](text="via explicit key", key_alias="alice", api_key=api_key)
    assert not _is_error(res), res

    # (b) explicit unknown key, alias -> valid: UNAUTHORIZED, alias not used.
    res = tools["remember"](text="via bogus explicit", key_alias="alice", api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")


@requires_db
def test_alias_beats_env_fallback(tools, api_key, tmp_path, monkeypatch):
    """The alias is consulted before the env fallback, in both directions."""
    monkeypatch.delenv(KEYRING_PATH_ENV, raising=False)
    bogus, _bogus_hash = generate_key()
    path = _write_keyring(tmp_path, {"alice": api_key})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    # (a) env -> unknown key, alias -> valid: succeeds via the alias.
    monkeypatch.setenv(API_KEY_ENV, bogus)
    res = tools["remember"](text="via alias over env", key_alias="alice")
    assert not _is_error(res), res
    res = tools["recall"](namespace="default", thread_id="default", key_alias="alice")
    assert not _is_error(res), res
    assert [m["content"] for m in res["memories"]] == ["via alias over env"]

    # (b) env -> valid key, alias -> unknown: closed NOT_FOUND, env not used.
    monkeypatch.setenv(API_KEY_ENV, api_key)
    res = tools["remember"](text="via unknown alias over env", key_alias="ghost")
    assert _is_error(res, "NOT_FOUND")


@requires_db
def test_unknown_alias_returns_closed_not_found_envelope(
    tools, api_key, tmp_path, monkeypatch
):
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    path = _write_keyring(tmp_path, {"alice": api_key})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    res = tools["remember"](text="x", key_alias="ghost")
    assert set(res.keys()) == {"error"}
    assert _is_error(res, "NOT_FOUND")
    assert res["error"]["details"]["alias"] == "ghost"


@requires_db
def test_keyring_unset_parity_with_default_path(tools, api_key, monkeypatch):
    """With $AGENTS_MEMORY_KEYRING unset the default path is unchanged:
    explicit key works, env fallback works, missing key is UNAUTHORIZED."""
    monkeypatch.delenv(KEYRING_PATH_ENV, raising=False)
    monkeypatch.delenv(API_KEY_ENV, raising=False)

    res = tools["remember"](text="explicit key still works", api_key=api_key)
    assert not _is_error(res), res

    monkeypatch.setenv(API_KEY_ENV, api_key)
    res = tools["remember"](text="env fallback still works")
    assert not _is_error(res), res

    monkeypatch.delenv(API_KEY_ENV, raising=False)
    res = tools["remember"](text="no key at all")
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "missing"


@requires_db
def test_malformed_keyring_file_is_closed_envelope_not_traceback(
    tools, api_key, tmp_path, monkeypatch
):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv(KEYRING_PATH_ENV, str(path))
    monkeypatch.delenv(API_KEY_ENV, raising=False)

    res = tools["remember"](text="x", key_alias="alice")
    assert set(res.keys()) == {"error"}
    assert _is_error(res, "VALIDATION_ERROR")


# --------------------------------------------------------------------------
# Team keys through an alias — the shared-scope flow is unchanged.
# --------------------------------------------------------------------------


@requires_db
def test_team_key_alias_works_end_to_end(tools, conn, tmp_path, monkeypatch):
    team = f"team_{uuid.uuid4().hex}"
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    monkeypatch.delenv(API_KEY_ENV, raising=False)
    path = _write_keyring(tmp_path, {"crew": team_key})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    res = tools["remember"](
        text="team note via alias", namespace="team-ns", thread_id="t1", key_alias="crew"
    )
    assert not _is_error(res), res

    # start_investigation echoes the authenticated tenant — the alias must have
    # resolved to the TEAM key's identity, not the caller's personal one.
    res = tools["start_investigation"](title="team study", key_alias="crew")
    assert not _is_error(res), res
    assert res["tenant"] == team

    res = tools["recall"](namespace="team-ns", thread_id="t1", key_alias="crew")
    assert not _is_error(res), res
    assert [m["content"] for m in res["memories"]] == ["team note via alias"]


@requires_db
def test_removed_member_alias_hits_membership_exchange(
    tools, conn, tmp_path, monkeypatch
):
    """Removal takes effect on the next resolve: the alias still maps to a real
    key, so the membership exchange is what fails — closed NOT_FOUND, the same
    ownership-404 shape as a direct team-key call, never a traceback."""
    team = f"team_{uuid.uuid4().hex}"
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    monkeypatch.delenv(API_KEY_ENV, raising=False)
    path = _write_keyring(tmp_path, {"crew": team_key})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    res = tools["remember"](text="before removal", key_alias="crew")
    assert not _is_error(res), res

    _remove_membership(conn, team, USER)

    res = tools["remember"](text="after removal", key_alias="crew")
    assert set(res.keys()) == {"error"}
    assert _is_error(res, "WORKSPACE_NOT_AVAILABLE")


@requires_db
def test_injected_keyring_beats_env_file(tools, repo, api_key, tmp_path, monkeypatch):
    """build_server(keyring=...) mirrors the repo/index injection pattern: the
    injected ring wins even when the env file maps the same alias elsewhere."""
    bogus, _bogus_hash = generate_key()
    path = _write_keyring(tmp_path, {"alice": bogus})
    monkeypatch.setenv(KEYRING_PATH_ENV, path)

    mcp = build_server(repo=repo, keyring=Keyring({"alice": api_key}))
    injected = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = injected["start_investigation"](title="injected ring study", key_alias="alice")
    assert not _is_error(res), res
    assert res["tenant"] == TENANT
