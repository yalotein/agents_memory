"""Tests for the memory MCP server (T4) — auth wiring, per-tool behavior, ordering.

Isolation contract (same recipe as ``test_repo.py``): every DB test runs inside
ONE outer transaction on a single connection that is **rolled back** in teardown,
so the live ``agents_memory`` schema is never mutated. The server is built with a
``MemoryRepo.bound(connection)`` so both the tool calls (SAVEPOINTs) AND the
auth-key lookup (``KeyResolver`` reading ``api_keys``) run on that same
rolled-back connection — including the ``api_keys`` row we insert for the test.

What is asserted here:
  * **tool ordering** — the registered list leads with the memory verbs and
    ``search_corpus`` (the mock) is strictly last; no retrieve/search verb sits
    above a memory verb. (No DB needed.)
  * **per-tool happy path** — each of the 8 tools returns its expected shape
    under a valid ``sk_am_`` key.
  * **auth-fail** — a missing / bad-prefix / unknown / revoked key returns the
    closed ``UNAUTHORIZED`` envelope and never touches the store.
  * **bad-args** — invalid arguments return the closed ``VALIDATION_ERROR``
    envelope (not a raw traceback).
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import TOOL_ORDER, build_server

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason=f"{APP_DSN_ENV} not configured (env or secrets.env)"
)

TENANT = "t_server_test"
USER = "u_server_test"

# A clearly-unreachable DSN: localhost on a closed port -> connection refused on
# connect (no live DB involved, so these tests need no fixture and leave no rows).
_DEAD_URL = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"


# --------------------------------------------------------------------------
# Tool ordering — no DB needed (memory verbs first; search_corpus last).
# --------------------------------------------------------------------------


class _FakeRepo:
    """A stand-in repo so the server can be built without a live DSN.

    Tool registration never touches the repo (the repo is only used inside a
    tool *call*), so the ordering assertions need no database at all.
    """


def _tool_names(mcp) -> list[str]:
    return [t.name for t in mcp._tool_manager.list_tools()]


def test_registered_tool_list_leads_with_memory_verbs():
    mcp = build_server(repo=_FakeRepo())
    names = _tool_names(mcp)

    # Exact canonical order, and it equals the documented TOOL_ORDER.
    assert names == list(TOOL_ORDER)

    memory_verbs = [
        "start_investigation",
        "record_finding",
        "record_ruled_out",
        "record_claim_provenance",
        "recall_investigation",
        "what_have_we_ruled_out",
        "provenance_for",
        "remember",
        "recall",
        "forget",
        "recall_latest",
        "list_my_memory",
    ]
    # All memory verbs appear, in order, before anything else.
    assert names[: len(memory_verbs)] == memory_verbs

    # search_corpus and search_memory exist and are strictly last (retrieval verbs).
    assert names[-2:] == ["search_memory", "search_corpus"]
    assert names.count("search_memory") == 1
    assert names.count("search_corpus") == 1
    # No search/retrieve/query verb sits above the memory verbs.
    first_search_idx = min(
        i for i, n in enumerate(names) if "search" in n or "retriev" in n
    )
    assert first_search_idx >= len(memory_verbs)


def test_tools_carry_proactive_capture_descriptions():
    """The capture verbs must nudge the agent to PROPOSE recording (UX invariant)."""
    mcp = build_server(repo=_FakeRepo())
    by_name = {t.name: t for t in mcp._tool_manager.list_tools()}
    for verb in ("record_finding", "record_ruled_out", "record_claim_provenance"):
        desc = (by_name[verb].description or "").lower()
        assert "propose" in desc, f"{verb} description should prompt proactive proposal"


# --------------------------------------------------------------------------
# DB-backed fixtures (rolled-back transaction; api_keys seeded in-txn).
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
    """Mint an sk_am_ key and insert its HASH into api_keys (rolled back).

    Returns the plaintext key for the test to present. Only the hash is stored,
    mirroring production; the row vanishes on rollback.
    """
    plaintext, key_hash = generate_key()  # sk_am_ prefix by default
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
def revoked_key(conn: sa.Connection) -> str:
    plaintext, key_hash = generate_key()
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
    return {t.name: t.fn for t in mcp._tool_manager.list_tools()}


def _new_investigation_id() -> str:
    return str(uuid.uuid4())


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    if code is not None:
        return result["error"]["code"] == code
    return True


# --------------------------------------------------------------------------
# Per-tool happy path (valid key -> expected shape, no error envelope).
# --------------------------------------------------------------------------


@requires_db
def test_start_investigation_happy_path(tools, api_key):
    inv = _new_investigation_id()
    res = tools["start_investigation"](investigation_id=inv, title="FTO X", api_key=api_key)
    assert not _is_error(res)
    assert res["investigation_id"] == inv
    # Tenant/user come from the KEY, never the client.
    assert res["tenant"] == TENANT
    assert res["user_id"] == USER
    assert res["event_id"]


@requires_db
def test_record_finding_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_finding"](
        investigation_id=inv, summary="claim 1 anticipated", status="decided", api_key=api_key
    )
    assert not _is_error(res)
    assert res["summary"] == "claim 1 anticipated"
    assert res["status"] == "decided"
    assert res["event_id"]


@requires_db
def test_record_ruled_out_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_ruled_out"](
        investigation_id=inv, direction="material swap", reason="cost", api_key=api_key
    )
    assert not _is_error(res)
    assert res["direction"] == "material swap"
    assert res["reason"] == "cost"


@requires_db
def test_record_claim_provenance_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_claim_provenance"](
        investigation_id=inv,
        claim="the flange is disclosed",
        source="US1234567B2",
        quote="...wherein the flange extends radially...",
        stance="contradict",
        locator={"page": 4, "col": 4},
        api_key=api_key,
    )
    assert not _is_error(res)
    assert res["claim"] == "the flange is disclosed"
    assert res["stance"] == "contradict"
    assert res["event_id"]


@requires_db
def test_recall_investigation_returns_compression(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, title="t", api_key=api_key)
    tools["record_finding"](
        investigation_id=inv, summary="decided thing", status="decided", api_key=api_key
    )
    tools["record_finding"](
        investigation_id=inv, summary="open thing", status="open", api_key=api_key
    )
    tools["record_ruled_out"](
        investigation_id=inv, direction="dead end", reason="no basis", api_key=api_key
    )
    tools["record_claim_provenance"](
        investigation_id=inv,
        claim="open thing",
        source="SRC-1",
        quote="the receipt",
        stance="contradict",
        api_key=api_key,
    )
    res = tools["recall_investigation"](investigation_id=inv, api_key=api_key)
    assert not _is_error(res)
    # COMPRESSION shape exactly — not a timeline dump.
    assert set(res.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
    }
    assert "events" not in res and "timeline" not in res
    assert any("decided thing" in s for s in res["decided"])
    assert any("open thing" in s for s in res["what_matters_now"])
    # Ruled-out door is settled, and lives in `decided` (not `why` counts).
    assert any("dead end" in s for s in res["decided"])
    # CRITICAL de-alias gate: priorities != gaps.
    assert res["what_matters_now"] != res["still_open"]
    # `why` is grounded in a real citation (source + quote), not a count tally.
    assert "SRC-1" in res["why"] and "the receipt" in res["why"]
    assert "provenance link" not in res["why"]


@requires_db
def test_what_have_we_ruled_out_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_ruled_out"](
        investigation_id=inv, direction="path A", reason="r1", api_key=api_key
    )
    res = tools["what_have_we_ruled_out"](investigation_id=inv, api_key=api_key)
    assert not _is_error(res)
    assert res["investigation_id"] == inv
    assert [r["direction"] for r in res["ruled_out"]] == ["path A"]
    assert res["ruled_out"][0]["reason"] == "r1"


@requires_db
def test_provenance_for_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_claim_provenance"](
        investigation_id=inv,
        claim="claim Q",
        source="US7654321B1",
        quote="the exact quote",
        stance="support",
        api_key=api_key,
    )
    res = tools["provenance_for"](investigation_id=inv, claim="claim Q", api_key=api_key)
    assert not _is_error(res)
    assert res["claim"] == "claim Q"
    assert len(res["provenance"]) == 1
    row = res["provenance"][0]
    assert row["source_ref"] == "US7654321B1"
    assert row["quote"] == "the exact quote"
    assert row["stance"] == "support"


@requires_db
def test_remember_recall_forget_happy_path(tools, api_key):
    res = tools["remember"](
        text="always use pytest",
        kind="preference",
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert res["kind"] == "preference"
    memory_id = res["memory_id"]

    res = tools["recall"](
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 1
    assert res["memories"][0]["content"] == "always use pytest"

    res = tools["forget"](
        memory_id=memory_id,
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert res["status"] == "forgotten"

    res = tools["recall"](
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 0


@requires_db
def test_recall_latest_and_list_my_memory(tools, api_key):
    tools["remember"](
        text="service runs on :8009",
        kind="fact",
        namespace="project-x",
        thread_id="thread-a",
        api_key=api_key,
    )
    tools["remember"](
        text="use pytest",
        kind="preference",
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )

    res = tools["list_my_memory"](api_key=api_key)
    assert not _is_error(res)
    summaries = res["summaries"]
    assert len(summaries) == 2
    # Most recently active first.
    assert summaries[0]["namespace"] == "defaults"

    res = tools["recall_latest"](api_key=api_key)
    assert not _is_error(res)
    assert res["namespace"] == "defaults"
    assert len(res["memories"]) == 1
    assert res["memories"][0]["content"] == "use pytest"


@requires_db
def test_remember_cross_tenant_is_isolated(tools, api_key):
    tools["remember"](
        text="tenant secret",
        namespace="default",
        thread_id="t1",
        api_key=api_key,
    )
    # A different tenant's key would see nothing, but with the same key we can
    # at least verify the namespace/thread gate works.
    res = tools["recall"](
        namespace="other",
        thread_id="t1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 0


@requires_db
def test_search_corpus_mock_fallback_when_unconfigured(tools, api_key):
    res = tools["search_corpus"](query="flange radial extension", top_k=2, api_key=api_key)
    assert not _is_error(res)
    assert res["source"] == "mock"
    assert res["query"] == "flange radial extension"
    assert len(res["results"]) == 2
    assert res["results"][0]["source_ref"].startswith("MOCK-DOC-")


@requires_db
def test_search_corpus_still_mock_when_dataset_given_but_no_ragflow_key(tools, api_key):
    # dataset_id present but RAGFLOW_API_KEY absent in test env -> must degrade to mock.
    res = tools["search_corpus"](
        query="flange radial extension", top_k=2, dataset_id="some-dataset", api_key=api_key
    )
    assert not _is_error(res)
    assert res["source"] == "mock"
    assert len(res["results"]) == 2


@requires_db
def test_search_memory_degraded_when_index_not_configured(tools, api_key):
    res = tools["search_memory"](query="pytest", top_k=3, api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert res["results"] == []


# --------------------------------------------------------------------------
# Auth failures -> closed UNAUTHORIZED envelope (every tool gates on the key).
# --------------------------------------------------------------------------


@requires_db
def test_missing_key_is_unauthorized(tools):
    inv = _new_investigation_id()
    res = tools["start_investigation"](investigation_id=inv, api_key=None)
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "missing"


@requires_db
def test_bad_prefix_key_is_unauthorized(tools):
    inv = _new_investigation_id()
    res = tools["recall_investigation"](investigation_id=inv, api_key="sk_wrong_abc123")
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "bad_prefix"


@requires_db
def test_unknown_key_is_unauthorized(tools):
    # Well-formed sk_am_ key that was never inserted into api_keys.
    bogus, _ = generate_key()
    inv = _new_investigation_id()
    res = tools["start_investigation"](investigation_id=inv, api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "unknown"


@requires_db
def test_revoked_key_is_unauthorized(tools, revoked_key):
    inv = _new_investigation_id()
    res = tools["start_investigation"](investigation_id=inv, api_key=revoked_key)
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "revoked"


@requires_db
def test_auth_fail_does_not_touch_store(tools, conn):
    """A rejected key must never write — store stays empty for that scope."""
    bogus, _ = generate_key()
    inv = _new_investigation_id()
    res = tools["record_finding"](
        investigation_id=inv, summary="should not persist", api_key=bogus
    )
    assert _is_error(res, "UNAUTHORIZED")
    n = conn.execute(
        sa.text(
            "SELECT count(*) FROM agents_memory.investigation_events "
            "WHERE investigation_id = :i"
        ),
        {"i": inv},
    ).scalar_one()
    assert n == 0


# --------------------------------------------------------------------------
# Bad args -> closed VALIDATION_ERROR / NOT_FOUND envelope (no traceback).
# --------------------------------------------------------------------------


@requires_db
def test_bad_stance_is_validation_error(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_claim_provenance"](
        investigation_id=inv, claim="c", stance="maybe", api_key=api_key
    )
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_empty_summary_is_validation_error(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_finding"](investigation_id=inv, summary="   ", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_empty_investigation_id_starts_with_server_generated_uuid(tools, api_key):
    """Empty investigation_id -> server mints a fresh UUID and returns it.

    This is the uuid-handling fix: opening a NEW investigation with no id must
    succeed (server-generated), never collapse to INTERNAL_ERROR.
    """
    res = tools["start_investigation"](investigation_id="", title="new study", api_key=api_key)
    assert not _is_error(res), res
    inv = res["investigation_id"]
    assert inv and uuid.UUID(inv)  # a real, parseable UUID was returned
    assert res["tenant"] == TENANT and res["user_id"] == USER


@requires_db
def test_omitted_investigation_id_starts_with_server_generated_uuid(tools, api_key):
    res = tools["start_investigation"](title="another study", api_key=api_key)
    assert not _is_error(res), res
    assert uuid.UUID(res["investigation_id"])


@requires_db
def test_non_uuid_investigation_id_is_validation_error_not_internal(tools, api_key):
    """A malformed (non-UUID) id is a structured VALIDATION_ERROR, NOT a crash.

    This is the precise bug: a non-uuid id used to reach the uuid column and
    surface as an opaque INTERNAL_ERROR. It must now fail closed and typed.
    """
    res = tools["start_investigation"](investigation_id="not-a-uuid", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR"), res
    assert res["error"]["code"] != "INTERNAL_ERROR"


@requires_db
def test_non_uuid_recall_is_validation_error_not_internal(tools, api_key):
    res = tools["recall_investigation"](investigation_id="still-not-a-uuid", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR"), res


@requires_db
def test_recall_unknown_investigation_is_not_found(tools, api_key):
    # Valid key, but no such investigation in this scope -> ownership-404.
    res = tools["recall_investigation"](
        investigation_id=_new_investigation_id(), api_key=api_key
    )
    assert _is_error(res, "NOT_FOUND")


# --------------------------------------------------------------------------
# CRITICAL: identity comes from the key, so a second user cannot read the first.
# --------------------------------------------------------------------------


@requires_db
def test_cross_user_isolation_via_distinct_keys(tools, conn, api_key):
    """A key bound to a different user cannot recall the first user's data."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, title="A's", api_key=api_key)
    tools["record_finding"](
        investigation_id=inv, summary="A secret", status="decided", api_key=api_key
    )

    # Mint a second key for a DIFFERENT user in the same tenant (rolled back).
    other_plain, other_hash = generate_key()
    conn.execute(
        sa.text(
            """
            INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
            VALUES (:h, :t, :u, 'active')
            """
        ),
        {"h": other_hash, "t": TENANT, "u": "u_other_user"},
    )

    # Same investigation_id, but the other user's key -> ownership-404, not A's data.
    res = tools["recall_investigation"](investigation_id=inv, api_key=other_plain)
    assert _is_error(res, "NOT_FOUND")


# --------------------------------------------------------------------------
# CRITICAL (dsn-down gate): an unreachable store surfaces a STRUCTURED tool
# error envelope (MEMORY_STORE_UNAVAILABLE) — never a crash, never a silent /
# empty success. These need no live DB: the dead DSN refuses on connect, so the
# tools fail-closed at the auth lookup (which reads api_keys through the repo's
# own connection) and nothing is ever written.
# --------------------------------------------------------------------------


@pytest.fixture
def dead_tools() -> dict:
    """Tools wired to a repo whose DSN is unreachable (no live DB touched)."""
    repo = MemoryRepo.from_url(_DEAD_URL, connect_timeout=2)
    try:
        mcp = build_server(repo=repo)
        yield {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    finally:
        repo.dispose()


def _wellformed_key() -> str:
    # A syntactically valid sk_am_ key. It can't be verified because the api_keys
    # lookup itself hits the dead DSN -> the store-unreachable error must win over
    # any "unknown key" verdict (DB-down must never masquerade as bad-key).
    plaintext, _ = generate_key()
    return plaintext


@pytest.mark.parametrize(
    "call",
    [
        lambda t, k: t["start_investigation"](investigation_id="i", title="x", api_key=k),
        lambda t, k: t["record_finding"](investigation_id="i", summary="s", api_key=k),
        lambda t, k: t["record_ruled_out"](investigation_id="i", direction="d", reason="r", api_key=k),
        lambda t, k: t["record_claim_provenance"](
            investigation_id="i", claim="c", source="S", quote="q", stance="support", api_key=k
        ),
        lambda t, k: t["recall_investigation"](investigation_id="i", api_key=k),
        lambda t, k: t["what_have_we_ruled_out"](investigation_id="i", api_key=k),
        lambda t, k: t["provenance_for"](investigation_id="i", claim="c", api_key=k),
    ],
    ids=[
        "start_investigation",
        "record_finding",
        "record_ruled_out",
        "record_claim_provenance",
        "recall_investigation",
        "what_have_we_ruled_out",
        "provenance_for",
    ],
)
def test_dsn_down_surfaces_structured_envelope_per_tool(dead_tools, call):
    """Every memory tool returns the closed MEMORY_STORE_UNAVAILABLE envelope.

    Skepticism baked in: the result must be a dict carrying an ``error`` (never a
    silent ``{}`` / ``[]`` / partial success), the code must be the specific
    store-unreachable code (not the generic INTERNAL_ERROR catch-all, and not an
    UNAUTHORIZED that would hide a DB outage behind a fake "bad key"), and the
    call must not raise.
    """
    res = call(dead_tools, _wellformed_key())
    assert isinstance(res, dict), f"tool returned non-dict on DSN-down: {res!r}"
    assert "error" in res, f"DSN-down produced a silent/empty success: {res!r}"
    assert res["error"]["code"] == "MEMORY_STORE_UNAVAILABLE", res["error"]
    # The details carry the underlying cause for operators, not a key/secret.
    assert res["error"]["details"].get("cause") in {"OperationalError", "TimeoutError"}
    assert "request_id" in res["error"] and "timestamp" in res["error"]


def test_dsn_down_search_corpus_fails_closed_not_canned(dead_tools):
    """The search mock must NOT return canned hits when the store is down.

    search_corpus never touches the store in its body, but auth resolution does;
    an unverifiable identity (DB down) must collapse to the structured
    MEMORY_STORE_UNAVAILABLE envelope, never leak mock results to an
    unauthenticated caller.
    """
    res = dead_tools["search_corpus"](query="flange", top_k=3, api_key=_wellformed_key())
    assert isinstance(res, dict)
    assert _is_error(res, "MEMORY_STORE_UNAVAILABLE"), res
    assert "results" not in res and "mock" not in res


def test_dsn_down_missing_key_still_unauthorized_no_db_call(dead_tools):
    """A *missing* key fails the cheap structural gate BEFORE any store call.

    Even with the store down, an empty key is rejected as UNAUTHORIZED/missing
    (verify_key short-circuits before the lookup), so the auth posture does not
    regress just because the DB is unreachable.
    """
    res = dead_tools["start_investigation"](investigation_id="i", api_key=None)
    assert _is_error(res, "UNAUTHORIZED")
    assert res["error"]["details"]["reason"] == "missing"
