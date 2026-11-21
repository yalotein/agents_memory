"""Pytest fixtures shared by the memory tests.

Hermeticity: the recall tests assert the deterministic heuristic narrative
(`repo.recall` defaults to ``use_llm=True``, but ``narrate`` only calls a real
LLM when one is configured). If a developer has live LLM creds in their
environment (e.g. after ``source secrets.env`` with a real OpenRouter key), the
recall tests would otherwise hit the network and assert against non-deterministic
model output. This autouse fixture clears the LLM env so ``load_llm_config()`` is
unusable and recall always takes the heuristic path here. The live LLM narrative
is exercised out-of-band, not in this suite.
"""

from __future__ import annotations

import pytest

_LLM_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "RAGFLOW_LLM_API_KEY",
    "RAGFLOW_LLM_BASE_URL",
    "AGENTS_MEMORY_RECALL_MODEL",
)


@pytest.fixture(autouse=True)
def _force_heuristic_recall(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _LLM_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# Shared rolled-back-transaction fixtures for the test_repo_* modules.
# ---------------------------------------------------------------------------

import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory import _repo_test_support as _support
from extensions.memory._server_test_support import TENANT, USER, _tool_fns
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import build_server


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _support._APP_URL is not None
    eng = sa.create_engine(
        _support._APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def owner_engine() -> sa.Engine:
    assert _support._OWNER_URL is not None
    eng = sa.create_engine(
        _support._OWNER_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


def _app_transaction(owner_engine: sa.Engine, *, rls: bool):
    """An owner transaction that switches to am_app (optionally with RLS on), rolled back."""
    connection = owner_engine.connect()
    trans = connection.begin()
    try:
        if rls:
            _support.set_rls_tables(connection, enabled=True)
        connection.execute(sa.text("SET LOCAL ROLE am_app"))
        yield connection
    finally:
        trans.rollback()
        connection.close()


@pytest.fixture
def conn(owner_engine: sa.Engine):
    """An am_app connection in an outer transaction that is rolled back.

    Nothing this test writes is ever committed to the live schema; ``as_owner`` seeds as
    the owner inside the same transaction.
    """
    yield from _app_transaction(owner_engine, rls=False)


@pytest.fixture
def rls_conn(owner_engine: sa.Engine):
    """Like ``conn``, with row-level security enabled on every non-exempt table (ACCESS
    EXCLUSIVE locks until rollback, so DB tests run serially)."""
    yield from _app_transaction(owner_engine, rls=True)


@pytest.fixture
def conn_as_owner(request: pytest.FixtureRequest):
    """Opt-in (``pytest.mark.usefixtures("conn_as_owner")``): tests on ``conn`` run as the owner.

    For schema checks, where row-level security would mask CHECK, trigger and index
    behaviour (grant tests switch to am_app themselves), and for code the owner DSN runs.
    """
    if "conn" in request.fixturenames:
        request.getfixturevalue("conn").execute(sa.text("RESET ROLE"))  # the rollback ends it
    yield


@pytest.fixture
def repo(conn: sa.Connection) -> MemoryRepo:
    return MemoryRepo.bound(conn)


# ---------------------------------------------------------------------------
# MCP server fixtures shared by the test_server* modules (keys rolled back).
# ---------------------------------------------------------------------------


@pytest.fixture
def api_key(conn: sa.Connection) -> str:
    """Mint an sk_am_ key and insert its HASH into api_keys (rolled back).

    Returns the plaintext key for the test to present. Only the hash is stored,
    mirroring production; the row vanishes on rollback.
    """
    plaintext, key_hash = generate_key()  # sk_am_ prefix by default
    with _support.as_owner(conn):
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
def personal_tenant() -> str:
    return TENANT  # the tenant of the ``api_key`` fixture


@pytest.fixture
def revoked_key(conn: sa.Connection) -> str:
    plaintext, key_hash = generate_key()
    with _support.as_owner(conn):
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
                VALUES (:h, :t, :u, 'revoked')
                """
            ),
            {"h": key_hash, "t": TENANT, "u": USER},
        )
    return plaintext


@pytest.fixture
def tools(repo: MemoryRepo) -> dict:
    """The registered tool callables, keyed by name (calls run on the bound repo)."""
    mcp = build_server(repo=repo)
    return _tool_fns(mcp)
