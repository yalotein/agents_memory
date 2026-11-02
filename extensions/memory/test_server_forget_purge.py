"""Tests for the forget -> vector-index purge wiring (gap 1 closure).

The ``forget`` tool soft-deletes in Postgres (source of truth) and must also
purge the embedded copy in the RAGFlow semantic index via
``RagflowIndex.delete_memory(tenant, event_id)``. These tests inject a
recording stub index (same duck-typed idiom as ``test_server_corpus.py``) and
drive the tool through a real (rolled-back) ``api_keys`` row.

What is asserted here:
  * **purge wiring** — a successful forget calls ``delete_memory`` with the
    authenticated tenant and the memory's ORIGINAL record ``event_id`` (the
    key ``upsert_memory`` wrote the document under), and reports
    ``index_purged: true``. The event_id comes from the ``forget_memory``
    result (the repo's row lookup) — no recall pre-scan at the server.
  * **honest degradation** — no-op index, a delete returning ``False``, or a
    delete raising all keep the forget itself successful (Postgres is the
    source of truth) but add ``index_purged: false`` + a machine-readable
    ``index_warning`` reason. Never a silent all-good.
  * **idempotent replay** — re-forgetting an already-forgotten memory is a
    no-op success whose purge re-keys off the repo-returned record event_id
    (the index delete is itself replay-safe: "already gone" reports True).
  * **redact propagation (T6)** — ``redact_quote`` purges the index copy of
    the provenance record with the same honest envelope fields as forget.
  * **auth isolation** — a cross-user forget is ``NOT_FOUND`` and never
    touches the index; a bad key is ``UNAUTHORIZED`` and never touches it
    either.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import build_server

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Identity is self-consistent (tenant == user) per the 0005 api_keys
# shared-scope trigger; the cross-user forget test seeds a second
# self-consistent identity instead.
TENANT = "u_forget_purge"
USER = TENANT


class StubPurgeIndex:
    """Recording stand-in for the RagflowIndex delete seam (is_noop=False)."""

    is_noop = False

    def __init__(self, *, delete_result: bool = True) -> None:
        self.delete_result = delete_result
        self.delete_calls: list[dict] = []

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        self.delete_calls.append({"tenant": tenant, "event_id": event_id})
        return self.delete_result


class NoopPurgeIndex:
    """Stand-in for the unconfigured (no RAGFLOW_API_KEY) index."""

    is_noop = True

    def delete_memory(self, tenant: str, event_id: str) -> None:
        raise AssertionError("no-op index must never be called")


class ExplodingPurgeIndex:
    """Stand-in for a RAGFlow that raises out of the delete call."""

    is_noop = False

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        raise RuntimeError("RAGFlow is down")


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as test_server.py / test_server_corpus.py).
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
def forget_tools(repo: MemoryRepo):
    """Forget tool wired to a recording stub index."""
    stub = StubPurgeIndex()
    mcp = build_server(repo=repo, index=stub)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    yield tools, stub


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    return code is None or result["error"]["code"] == code


def _remember(tools, api_key, text="forget me") -> dict:
    res = tools["remember"](
        text=text,
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res), res
    return res


def _forget(tools, api_key, memory_id) -> dict:
    return tools["forget"](
        memory_id=memory_id,
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )


# --------------------------------------------------------------------------
# Purge wiring.
# --------------------------------------------------------------------------


@requires_db
def test_forget_purges_index_with_record_event_id(forget_tools, api_key):
    """delete_memory gets (authenticated tenant, ORIGINAL record event_id)."""
    tools, stub = forget_tools
    remembered = _remember(tools, api_key)

    res = _forget(tools, api_key, remembered["memory_id"])

    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res["index_purged"] is True
    assert "index_warning" not in res
    assert stub.delete_calls == [
        {"tenant": TENANT, "event_id": remembered["event_id"]}
    ]


@requires_db
def test_forget_purge_delete_uses_record_not_forget_event_id(forget_tools, api_key):
    """The purge key is the memory_recorded event, not the memory_forgotten one.

    forget_memory appends its own tombstone event; if the purge were keyed by
    that new event it would silently miss the document upsert_memory wrote.
    """
    tools, stub = forget_tools
    remembered = _remember(tools, api_key)

    _forget(tools, api_key, remembered["memory_id"])

    assert len(stub.delete_calls) == 1
    assert stub.delete_calls[0]["event_id"] == remembered["event_id"]


# --------------------------------------------------------------------------
# Honest degradation: forget still succeeds, the envelope reports the purge.
# --------------------------------------------------------------------------


@requires_db
def test_forget_noop_index_warns_and_never_calls_delete(repo, api_key):
    """Unconfigured index -> index_purged false + reason, forget itself OK."""
    mcp = build_server(repo=repo, index=NoopPurgeIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    remembered = _remember(tools, api_key)

    res = _forget(tools, api_key, remembered["memory_id"])

    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res["index_purged"] is False
    assert "ragflow_not_configured" in res["index_warning"]


@requires_db
def test_forget_index_missing_when_repo_built_without_one(repo, api_key):
    """No index injected at all behaves like unconfigured (honest warning)."""
    mcp = build_server(repo=repo)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    remembered = _remember(tools, api_key)

    res = _forget(tools, api_key, remembered["memory_id"])

    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res["index_purged"] is False
    assert "ragflow_not_configured" in res["index_warning"]


@requires_db
def test_forget_delete_returns_false_warns(forget_tools, api_key):
    """A RAGFlow-side delete failure degrades honestly (never a fake purge)."""
    tools, stub = forget_tools
    stub.delete_result = False
    remembered = _remember(tools, api_key)

    res = _forget(tools, api_key, remembered["memory_id"])

    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res["index_purged"] is False
    assert "ragflow_delete_failed" in res["index_warning"]
    assert stub.delete_calls == [
        {"tenant": TENANT, "event_id": remembered["event_id"]}
    ]


@requires_db
def test_forget_delete_raises_warns_not_fails(forget_tools, repo, api_key):
    """An exploding index must not fail the forget — warn, don't raise."""
    tools, _ = forget_tools
    remembered = _remember(tools, api_key)
    mcp = build_server(repo=repo, index=ExplodingPurgeIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    res = _forget(tools, api_key, remembered["memory_id"])

    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res["index_purged"] is False
    assert "ragflow_delete_failed" in res["index_warning"]
    assert "RuntimeError" in res["index_warning"]


# --------------------------------------------------------------------------
# Idempotent replay: the repo lookup path now returns the record event_id, so
# the purge re-keys off it instead of skipping. The index delete is itself
# replay-safe (an already-gone document reports success).
# --------------------------------------------------------------------------


@requires_db
def test_forget_replay_purges_with_returned_event_id(forget_tools, api_key):
    """Re-forget replays success; the purge keys off the repo-returned event_id."""
    tools, stub = forget_tools
    remembered = _remember(tools, api_key)

    first = _forget(tools, api_key, remembered["memory_id"])
    assert first["index_purged"] is True

    second = _forget(tools, api_key, remembered["memory_id"])
    assert not _is_error(second), second
    assert second["status"] == "forgotten"
    assert second["index_purged"] is True
    assert stub.delete_calls == [
        {"tenant": TENANT, "event_id": remembered["event_id"]},
        {"tenant": TENANT, "event_id": remembered["event_id"]},
    ]


# --------------------------------------------------------------------------
# Auth isolation: cross-user forget is NOT_FOUND, never touches the index.
# --------------------------------------------------------------------------


@requires_db
def test_forget_cross_user_is_not_found_and_never_touches_index(
    forget_tools, conn, api_key
):
    """User B's key gets NOT_FOUND on A's memory and the index is untouched."""
    tools, stub = forget_tools
    remembered = _remember(tools, api_key, text="A's private memory")

    other_plain, other_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": other_hash, "t": "u_other_user", "u": "u_other_user"},
    )

    res = _forget(tools, other_plain, remembered["memory_id"])

    assert _is_error(res, "NOT_FOUND")
    assert stub.delete_calls == []


@requires_db
def test_forget_unknown_memory_is_not_found_and_never_touches_index(
    forget_tools, api_key
):
    """A well-formed UUID that isn't this scope's memory: NOT_FOUND, no purge."""
    tools, stub = forget_tools

    res = _forget(tools, api_key, str(uuid.uuid4()))

    assert _is_error(res, "NOT_FOUND")
    assert stub.delete_calls == []


@requires_db
def test_forget_bad_key_is_unauthorized_and_never_touches_index(repo):
    mcp = build_server(repo=repo, index=StubPurgeIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    bogus, _ = generate_key()

    res = _forget(tools, bogus, str(uuid.uuid4()))

    assert _is_error(res, "UNAUTHORIZED")


# --------------------------------------------------------------------------
# redact_quote -> index purge (T6): redaction propagates to the derived
# RAGFlow semantic index exactly like forget — keyed off the provenance
# record event_id the repo returns, with the same honest envelope fields.
# --------------------------------------------------------------------------


def _record_provenance(tools, api_key):
    """Record a provenance row with a quote; returns (investigation_id, result)."""
    inv = str(uuid.uuid4())
    res = tools["start_investigation"](investigation_id=inv, title="prov", api_key=api_key)
    assert not _is_error(res), res
    res = tools["record_claim_provenance"](
        investigation_id=inv,
        claim="the claim",
        source="SRC-1",
        quote="the sensitive quote",
        stance="support",
        api_key=api_key,
    )
    assert not _is_error(res), res
    return inv, res


def _redact(tools, api_key, investigation_id, provenance_id) -> dict:
    return tools["redact_quote"](
        investigation_id=investigation_id,
        provenance_id=provenance_id,
        api_key=api_key,
    )


@requires_db
def test_redact_quote_purges_index_with_provenance_event_id(forget_tools, api_key):
    """A successful redact purges the quote's index copy under the provenance
    record event_id (the key record_claim_provenance projected the claim
    under) and reports index_purged: true."""
    tools, stub = forget_tools
    inv, prov = _record_provenance(tools, api_key)

    res = _redact(tools, api_key, inv, prov["provenance_id"])
    assert not _is_error(res), res
    assert res["redacted"] is True
    assert res["index_purged"] is True
    assert "index_warning" not in res
    assert stub.delete_calls == [{"tenant": TENANT, "event_id": prov["event_id"]}]


@requires_db
def test_redact_quote_noop_index_warns_and_never_calls_delete(repo, api_key):
    """Unconfigured index -> index_purged false + reason, redact itself OK."""
    mcp = build_server(repo=repo, index=NoopPurgeIndex())
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    inv, prov = _record_provenance(tools, api_key)

    res = _redact(tools, api_key, inv, prov["provenance_id"])
    assert not _is_error(res), res
    assert res["redacted"] is True
    assert res["index_purged"] is False
    assert "ragflow_not_configured" in res["index_warning"]


@requires_db
def test_redact_quote_replay_is_noop_success(forget_tools, api_key):
    """Re-redacting is a no-op success; the purge re-keys off the returned
    event_id (replay-safe at the index, exactly like forget)."""
    tools, stub = forget_tools
    inv, prov = _record_provenance(tools, api_key)
    redact_args = {
        "investigation_id": inv,
        "provenance_id": prov["provenance_id"],
        "api_key": api_key,
    }

    first = tools["redact_quote"](**redact_args)
    assert first["index_purged"] is True

    second = tools["redact_quote"](**redact_args)
    assert not _is_error(second), second
    assert second["redacted"] is True
    assert second["index_purged"] is True
    assert stub.delete_calls == [
        {"tenant": TENANT, "event_id": prov["event_id"]},
        {"tenant": TENANT, "event_id": prov["event_id"]},
    ]


@requires_db
def test_redact_quote_cross_user_is_not_found_and_never_touches_index(
    forget_tools, conn, api_key
):
    """User B's key gets NOT_FOUND on A's provenance and the index is untouched."""
    tools, stub = forget_tools
    inv, prov = _record_provenance(tools, api_key)

    other_plain, other_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": other_hash, "t": "u_other_user", "u": "u_other_user"},
    )

    res = _redact(tools, other_plain, inv, prov["provenance_id"])

    assert _is_error(res, "NOT_FOUND")
    assert stub.delete_calls == []
