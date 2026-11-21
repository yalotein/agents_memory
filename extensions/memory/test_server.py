"""Tests for the memory MCP server (T4) — auth wiring, per-tool behavior, ordering.

Isolation contract (same recipe as ``test_repo.py``): every DB test runs inside
ONE outer transaction on a single connection that is **rolled back** in teardown,
so the live ``agents_memory`` schema is never mutated. The server is built with a
``MemoryRepo.bound(connection)`` so both the tool calls (SAVEPOINTs) AND the
auth-key lookup (``KeyResolver`` reading ``api_keys``) run on that same
rolled-back connection — including the ``api_keys`` row we insert for the test.

What is asserted here:
  * **tool ordering** — the registered list leads with the memory verbs and
    ``search_corpus`` (the retrieval proxy) is strictly last; no retrieve/search
    verb sits above a memory verb. (No DB needed.)
  * **per-tool happy path** — each of the tools returns its expected shape
    under a valid ``sk_am_`` key.
  * **auth-fail** — a missing / bad-prefix / unknown / revoked key returns the
    closed ``UNAUTHORIZED`` envelope and never touches the store.
  * **bad-args** — invalid arguments return the closed ``VALIDATION_ERROR``
    envelope (not a raw traceback).
  * **team isolation (M2)** — under a team key, members read each other's
    memories/investigations/provenance; personal memory never leaks across a
    team key; a removed member gets the closed NOT_FOUND envelope from EVERY
    tool; the owner override surfaces in ``forget`` with the repo-emitted
    audit verb; caller tags carrying reserved keys never reach the payload.
  * **exit disposal (REL-05)** — the env-default build path registers exactly
    one ``atexit`` hook disposing the repo engine pool and the index httpx
    pool; injected (test-owned) repos register nothing; the hook is
    best-effort (no client / raising close tolerated).
"""

from __future__ import annotations

import uuid
from unittest.mock import Mock

import pytest
import sqlalchemy as sa

from extensions.auth.apikey import Identity, generate_key
from extensions.memory import server as server_mod
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn
from extensions.memory.errors import MemoryError, MemoryErrorCode
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import TOOL_ORDER, KeyResolver, _ns_scope, build_server

# Skip DB-backed tests cleanly when the runtime DSN is absent.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

# Identities are self-consistent (tenant == user): the 0005 api_keys
# shared-scope trigger rejects any other non-team key. The cross-user
# isolation tests seed a second self-consistent identity ("u_other_user")
# whose tenant differs from TENANT's, preserving the isolation semantics.
TENANT = "u_server_test"
USER = TENANT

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
        "redact_quote",
        "list_investigations",
        "remember",
        "recall",
        "forget",
        "recall_latest",
        "list_my_memory",
    ]
    # All memory verbs appear, in order, before anything else.
    assert names[: len(memory_verbs)] == memory_verbs

    # Order invariants; TOOL_ORDER in server.py is the single source of order.
    assert len(set(names)) == len(names) == 29
    assert names.index("search_corpus") < names.index("create_annotation")
    assert names.index("list_my_teams") < names.index("index_projection_stats")
    assert names[-1] == "delete_prompt_template"
    assert names.count("search_memory") == 1
    assert names.count("search_corpus") == 1
    for verb in ("corpus_upload", "corpus_parse", "corpus_documents"):
        assert names.count(verb) == 1
    # No search/retrieve/query verb sits above the memory verbs.
    first_search_idx = min(i for i, n in enumerate(names) if "search" in n or "retriev" in n)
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


@requires_db
def test_prompt_template_mcp_crud_round_trip_and_conflict(tools, api_key):
    created = tools["create_prompt_template"](
        name="MCP QA", prompt="Cite only available evidence.", api_key=api_key
    )
    assert not _is_error(created)
    template_id = created["template_id"]
    assert created["scope"] == "personal"

    listed = tools["list_prompt_templates"](api_key=api_key)
    assert [row["template_id"] for row in listed["templates"]] == [template_id]
    assert _is_error(
        tools["create_prompt_template"](name="MCP QA", prompt="duplicate", api_key=api_key),
        "CONFLICT",
    )

    updated = tools["update_prompt_template"](
        template_id=template_id,
        name="MCP QA Updated",
        prompt="Return a short answer with citations.",
        api_key=api_key,
    )
    assert updated["name"] == "MCP QA Updated"
    assert tools["list_prompt_templates"](api_key=api_key)["templates"][0]["prompt"] == (
        "Return a short answer with citations."
    )
    deleted = tools["delete_prompt_template"](template_id=template_id, api_key=api_key)
    assert deleted == {"template_id": template_id, "deleted": True}
    assert tools["list_prompt_templates"](api_key=api_key)["templates"] == []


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
def test_record_claim_provenance_passes_source_title_and_metadata(tools, api_key, conn):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_claim_provenance"](
        investigation_id=inv,
        claim="the flange is disclosed",
        source="US1234567B2",
        source_version="v1",
        source_title="Flange patent",
        source_metadata={"kind": "patent"},
        quote="...wherein the flange extends radially...",
        api_key=api_key,
    )
    assert not _is_error(res)
    row = conn.execute(
        sa.text("SELECT title, metadata FROM agents_memory.sources WHERE id = :id"),
        {"id": res["source_id"]},
    ).first()
    assert row.title == "Flange patent"
    assert dict(row.metadata) == {"kind": "patent"}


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
    # COMPRESSION shape exactly — not a timeline dump. `budget` is the honest
    # packing report attached by the default budget_chars (see test_recall_budget).
    assert set(res.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
        "budget",
    }
    assert res["budget"]["used"] <= res["budget"]["limit"]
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
def test_redact_quote_hides_quote_from_all_read_paths(tools, api_key):
    """redact_quote -> provenance_for shows redacted, recall's why drops the text."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_finding"](
        investigation_id=inv, summary="claim 1 is anticipated", status="decided", api_key=api_key
    )
    res = tools["record_claim_provenance"](
        investigation_id=inv,
        claim="claim 1 is anticipated",
        source="US1234567B2",
        quote="the sensitive passage text",
        stance="contradict",
        api_key=api_key,
    )
    pid = res["provenance_id"]

    res = tools["redact_quote"](investigation_id=inv, provenance_id=pid, api_key=api_key)
    assert not _is_error(res), res
    assert res["redacted"] is True

    res = tools["provenance_for"](
        investigation_id=inv, claim="claim 1 is anticipated", api_key=api_key
    )
    row = res["provenance"][0]
    assert row["quote"] is None
    assert row["redacted"] is True
    # The structural citation survives: claim -> source link and stance stay.
    assert row["source_ref"] == "US1234567B2"
    assert row["stance"] == "contradict"

    res = tools["recall_investigation"](investigation_id=inv, api_key=api_key)
    assert "the sensitive passage text" not in res["why"]

    # Re-redact is an idempotent no-op success.
    res = tools["redact_quote"](investigation_id=inv, provenance_id=pid, api_key=api_key)
    assert not _is_error(res)
    assert res["redacted"] is True


@requires_db
def test_redact_quote_cross_user_is_not_found(tools, conn, api_key):
    """User B's key gets NOT_FOUND, never A's quote redacted."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, title="A's", api_key=api_key)
    pid = tools["record_claim_provenance"](
        investigation_id=inv,
        claim="c",
        source="S",
        quote="A quote",
        stance="support",
        api_key=api_key,
    )["provenance_id"]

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

    res = tools["redact_quote"](investigation_id=inv, provenance_id=pid, api_key=other_plain)
    assert _is_error(res, "NOT_FOUND")
    # A's quote survives the cross-user attempt.
    res = tools["provenance_for"](investigation_id=inv, claim="c", api_key=api_key)
    assert res["provenance"][0]["quote"] == "A quote"


@requires_db
def test_redact_quote_bad_id_is_validation_error(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["redact_quote"](investigation_id=inv, provenance_id="not-a-uuid", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_list_investigations_happy_path(tools, api_key):
    inv1 = _new_investigation_id()
    inv2 = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv1, title="FTO widget X", api_key=api_key)
    tools["record_finding"](
        investigation_id=inv1, summary="claim 1 anticipated", status="decided", api_key=api_key
    )
    tools["record_ruled_out"](
        investigation_id=inv1, direction="material swap", reason="cost", api_key=api_key
    )
    tools["start_investigation"](investigation_id=inv2, title="FTO gadget Y", api_key=api_key)

    res = tools["list_investigations"](api_key=api_key)
    assert not _is_error(res)
    rows = {r["id"]: r for r in res["investigations"]}
    assert set(rows) == {inv1, inv2}
    # Title, per-kind counts, and last activity are all projected per investigation.
    assert rows[inv1]["title"] == "FTO widget X"
    assert rows[inv1]["finding_count"] == 1
    assert rows[inv1]["ruled_out_count"] == 1
    assert rows[inv1]["provenance_count"] == 0
    assert rows[inv2]["title"] == "FTO gadget Y"
    assert rows[inv2]["finding_count"] == 0
    # last_activity is a real ISO timestamp on every row. (Cross-row recency
    # order is not asserted: inside one txn every event shares a timestamp, so
    # ties are plan-dependent.)
    for r in rows.values():
        assert r["last_activity"] and "T" in r["last_activity"]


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
    by_ns = {s["namespace"]: s for s in summaries}
    assert set(by_ns) == {"project-x", "defaults"}
    assert by_ns["project-x"]["memory_count"] == 1
    assert by_ns["defaults"]["memory_count"] == 1

    # recall_latest must follow the SAME freshest-first ordering as
    # list_my_memory. Exact timestamp ties inside one transaction are
    # plan-dependent (created_at defaults to transaction-time now()), so the
    # contract asserted here is internal consistency, not a specific winner.
    expected_content = {"project-x": "service runs on :8009", "defaults": "use pytest"}
    res = tools["recall_latest"](api_key=api_key)
    assert not _is_error(res)
    assert res["namespace"] in expected_content
    assert len(res["memories"]) == 1
    assert res["memories"][0]["content"] == expected_content[res["namespace"]]

    res2 = tools["list_my_memory"](api_key=api_key)
    assert res["namespace"] == res2["summaries"][0]["namespace"]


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
def test_recall_tool_since_until_validation_envelope(tools, api_key):
    res = tools["recall"](namespace="defaults", since="not-a-date", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")
    res = tools["recall"](
        namespace="defaults", since="2026-09-22", until="2026-09-21", api_key=api_key
    )
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_recall_tool_cross_scope_unions_and_isolates(tools, conn, api_key):
    """cross_scope=True unions the caller's namespaces (default + agent silos);
    another user's cross-scope recall still sees nothing."""
    tools["remember"](
        text="personal preference", namespace="default", thread_id="t1", api_key=api_key
    )
    tools["remember"](
        text="orchestrator episode", namespace="agent", thread_id="s1", api_key=api_key
    )

    res = tools["recall"](namespace="default", thread_id="t1", api_key=api_key)
    assert [m["content"] for m in res["memories"]] == ["personal preference"]

    res = tools["recall"](cross_scope=True, api_key=api_key)
    assert not _is_error(res)
    assert {m["content"] for m in res["memories"]} == {
        "personal preference",
        "orchestrator episode",
    }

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
    res = tools["recall"](cross_scope=True, api_key=other_plain)
    assert not _is_error(res)
    assert res["memories"] == []


@requires_db
def test_recall_investigation_since_window_tool(tools, api_key):
    """Window params on the compression tool: future window -> empty axes with
    the shape preserved; open window -> normal compression."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_finding"](
        investigation_id=inv, summary="settled thing", status="decided", api_key=api_key
    )

    res = tools["recall_investigation"](investigation_id=inv, since="2999-01-01", api_key=api_key)
    assert not _is_error(res)
    assert set(res.keys()) == {
        "investigation_id",
        "what_matters_now",
        "decided",
        "still_open",
        "why",
        "budget",
    }
    # The in-window activity is empty: the compression carries none of the
    # finding text (heuristic prose fills empty axes with its placeholder lines).
    assert "settled thing" not in str(res)

    res = tools["recall_investigation"](investigation_id=inv, since="2020-01-01", api_key=api_key)
    assert not _is_error(res)
    assert any("settled thing" in s for s in res["decided"])


@requires_db
def test_list_investigations_tool_since_validation(tools, api_key):
    res = tools["list_investigations"](until="not-a-date", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


@requires_db
def test_list_my_memory_tool_since_ok(tools, api_key):
    tools["remember"](text="recent memory", namespace="defaults", thread_id="s1", api_key=api_key)
    res = tools["list_my_memory"](since="2020-01-01", api_key=api_key)
    assert not _is_error(res)
    assert len(res["summaries"]) == 1
    res = tools["list_my_memory"](since="2999-01-01", api_key=api_key)
    assert not _is_error(res)
    assert res["summaries"] == []


@requires_db
def test_search_corpus_degraded_when_unconfigured(tools, api_key, monkeypatch):
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    res = tools["search_corpus"](query="flange radial extension", top_k=2, api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert res["results"] == []
    assert res["reason"]  # human-readable why
    assert "mock" not in str(res).lower()  # no fabricated MOCK-DOC results anywhere
    assert res["query"] == "flange radial extension"


@requires_db
def test_search_corpus_degraded_when_dataset_given_but_no_ragflow_key(tools, api_key, monkeypatch):
    # dataset_id present but RAGFLOW_API_KEY absent -> honest degraded, not canned hits.
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    res = tools["search_corpus"](
        query="flange radial extension", top_k=2, dataset_id="some-dataset", api_key=api_key
    )
    assert not _is_error(res)
    assert res["degraded"] is True
    assert res["results"] == []
    assert "mock" not in str(res).lower()


@requires_db
def test_search_memory_degraded_when_index_not_configured(tools, api_key):
    res = tools["search_memory"](query="pytest", top_k=3, api_key=api_key)
    assert not _is_error(res)
    assert res["degraded"] is True
    assert res["results"] == []


@requires_db
def test_search_memory_hits_carry_scope_metadata(conn, api_key):
    """Each memory hit carries the scope metadata the wedge uploaded at upsert
    time — event_id + namespace + thread_id — so a hit traces back to its
    investigation (namespace='investigation' ⇒ thread_id IS the id)."""

    class _MetadataIndex:
        is_noop = False

        def search(self, tenant, question, top_k=3, threshold=0.0, metadata_condition=None):
            return [
                {
                    "content": "claim 1 anticipated",
                    "score": 0.93,
                    "document_id": "doc-9",
                    "dataset_id": "ds-1",
                    "metadata": {
                        "wedge_tenant": tenant,
                        "event_id": "evt-42",
                        "namespace": "investigation",
                        "thread_id": str(inv),
                        "kind": "finding",
                        "status": "decided",
                    },
                }
            ]

    inv = _new_investigation_id()
    indexed_repo = MemoryRepo.bound(conn, index=_MetadataIndex())  # type: ignore[arg-type]
    mcp = build_server(repo=indexed_repo)
    indexed_tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    res = indexed_tools["search_memory"](query="anticipated claim", api_key=api_key)
    assert not _is_error(res), res
    assert res["degraded"] is False
    assert len(res["results"]) == 1
    meta = res["results"][0]["metadata"]
    assert meta["event_id"] == "evt-42"
    assert meta["namespace"] == "investigation"
    assert meta["thread_id"] == inv


@requires_db
def test_list_investigations_defaults_to_investigation_namespace(tools, api_key):
    """De-noised listing: by default only real investigations surface.
    General-memory event groups (uuid5, title-less) stay hidden unless the
    caller explicitly asks for their namespace."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, title="FTO widget X", api_key=api_key)
    tools["remember"](
        text="always use pytest",
        kind="preference",
        namespace="default",
        thread_id="session-1",
        api_key=api_key,
    )

    res = tools["list_investigations"](api_key=api_key)
    assert not _is_error(res), res
    assert [r["id"] for r in res["investigations"]] == [inv]

    res = tools["list_investigations"](namespace="investigation", api_key=api_key)
    assert not _is_error(res), res
    assert [r["id"] for r in res["investigations"]] == [inv]

    res = tools["list_investigations"](namespace="default", api_key=api_key)
    assert not _is_error(res), res
    rows = res["investigations"]
    assert len(rows) == 1
    assert rows[0]["id"] != inv
    assert rows[0]["title"] is None  # memory event group, not an investigation


@requires_db
def test_list_investigations_blank_namespace_is_validation_error(tools, api_key):
    res = tools["list_investigations"](namespace="   ", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")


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
    res = tools["record_finding"](investigation_id=inv, summary="should not persist", api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")
    n = conn.execute(
        sa.text(
            "SELECT count(*) FROM agents_memory.investigation_events WHERE investigation_id = :i"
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
def test_bad_finding_status_is_validation_error(tools, api_key):
    """A typo'd status surfaces the closed VALIDATION_ERROR envelope, not a mis-file."""
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    res = tools["record_finding"](
        investigation_id=inv, summary="conclusion", status="decieded", api_key=api_key
    )
    assert _is_error(res, "VALIDATION_ERROR")
    assert "error" not in tools["record_finding"](
        investigation_id=inv, summary="ok", status="closed", api_key=api_key
    )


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
    res = tools["recall_investigation"](investigation_id=_new_investigation_id(), api_key=api_key)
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

    # Mint a second key for a DIFFERENT self-consistent identity (rolled back):
    # the 0005 trigger forbids tenant != user keys, so B is its own tenant.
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

    # Same investigation_id, but the other user's key -> ownership-404, not A's data.
    res = tools["recall_investigation"](investigation_id=inv, api_key=other_plain)
    assert _is_error(res, "NOT_FOUND")


@requires_db
def test_list_investigations_cross_user_isolation(tools, conn, api_key):
    """User B's key must see NONE of user A's investigations in the listing."""
    inv_a = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv_a, title="A's private study", api_key=api_key)
    tools["record_finding"](
        investigation_id=inv_a, summary="A secret", status="decided", api_key=api_key
    )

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

    # A sees their own investigation...
    res = tools["list_investigations"](api_key=api_key)
    assert not _is_error(res)
    assert [r["id"] for r in res["investigations"]] == [inv_a]
    # ...and B's key lists nothing at all — no leak of id, title, or counts.
    res = tools["list_investigations"](api_key=other_plain)
    assert not _is_error(res)
    assert res["investigations"] == []


# --------------------------------------------------------------------------
# Membership exchange (M1, design §4.3): a shared-scope (team) identity must
# hold a memberships grant at resolve time. Failure is the ownership-404
# envelope — the same closed shape as a cross-tenant read, NOT an auth error.
# --------------------------------------------------------------------------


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


def _seed_membership(conn: sa.Connection, tenant: str, user: str, role: str = "member") -> None:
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
    """Mint a team key row directly (the 0005 trigger requires the membership
    row to exist first — that is the whole point of the exchange)."""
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


def _new_team_tenant() -> str:
    return f"team_{uuid.uuid4().hex}"


@requires_db
def test_resolver_team_key_with_membership_resolves(repo, conn):
    """The exchange passes for a current member: identity is the team's."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    ident = KeyResolver(repo).resolve(team_key)

    assert ident.tenant == team
    assert ident.user == USER


@requires_db
def test_resolver_removed_member_collapses_to_not_found(repo, conn):
    """Membership deletion is removal: the NEXT resolve fails with the
    ownership-404 MemoryError (NOT_FOUND), never an AuthError."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)
    resolver = KeyResolver(repo)
    assert resolver.resolve(team_key).tenant == team

    _remove_membership(conn, team, USER)

    with pytest.raises(MemoryError) as exc_info:
        resolver.resolve(team_key)
    assert exc_info.value.code == MemoryErrorCode.NOT_FOUND


@requires_db
def test_tool_with_removed_member_team_key_returns_not_found_envelope(tools, conn):
    """Through the MCP choke point the exchange failure is the closed
    NOT_FOUND envelope — deliberately NOT UNAUTHORIZED (design §4.3)."""
    team = _new_team_tenant()
    _seed_team(conn, team)
    _seed_membership(conn, team, USER)
    team_key = _seed_team_key(conn, team, USER)

    res = tools["remember"](text="team note", namespace="default", thread_id="t1", api_key=team_key)
    assert not _is_error(res), res

    _remove_membership(conn, team, USER)

    res = tools["remember"](
        text="team note 2", namespace="default", thread_id="t1", api_key=team_key
    )
    assert _is_error(res, "NOT_FOUND")


# --------------------------------------------------------------------------
# MCP-level team isolation matrix (M2, design §4.4-§4.6; acceptance checks
# 1-2): members read each other's team writes through every MCP surface;
# personal memory never crosses a team key; a removed member is a closed
# NOT_FOUND on EVERY tool that takes an api_key; the owner override is the
# one audited escalation; reserved caller tag keys never reach the payload.
# --------------------------------------------------------------------------


def _seed_two_member_team(conn: sa.Connection) -> tuple[str, str, str, str, str]:
    """Seed team + members A/B (both plain members) + their team keys.

    Returns ``(team, member_a, member_b, key_a, key_b)``.
    """
    team = _new_team_tenant()
    member_a, member_b = (f"u_{uuid.uuid4().hex[:12]}" for _ in range(2))
    _seed_team(conn, team)
    _seed_membership(conn, team, member_a)
    _seed_membership(conn, team, member_b)
    key_a = _seed_team_key(conn, team, member_a)
    key_b = _seed_team_key(conn, team, member_b)
    return team, member_a, member_b, key_a, key_b


@requires_db
def test_team_members_recall_each_others_memory(tools, conn):
    """B recalls A's team writes through the MCP remember/recall verbs."""
    _team, _a, _b, key_a, key_b = _seed_two_member_team(conn)

    res = tools["remember"](
        text="A's team note",
        namespace="team-ns",
        thread_id="t1",
        api_key=key_a,
    )
    assert not _is_error(res), res
    tools["remember"](
        text="A's other-namespace note",
        namespace="team-other",
        thread_id="t2",
        api_key=key_a,
    )

    # Same namespace/thread: B sees A's memory under the team key.
    res = tools["recall"](namespace="team-ns", thread_id="t1", api_key=key_b)
    assert not _is_error(res), res
    assert [m["content"] for m in res["memories"]] == ["A's team note"]

    # cross_scope=true spans ALL members' memories across all team namespaces.
    res = tools["recall"](cross_scope=True, api_key=key_b)
    assert not _is_error(res), res
    assert {m["content"] for m in res["memories"]} == {
        "A's team note",
        "A's other-namespace note",
    }


@requires_db
def test_team_members_share_investigation_and_provenance(tools, conn):
    """The full investigation flow is team-visible: A writes, B reads."""
    _team, _a, _b, key_a, key_b = _seed_two_member_team(conn)
    inv = _new_investigation_id()

    res = tools["start_investigation"](investigation_id=inv, title="Team FTO", api_key=key_a)
    assert not _is_error(res), res
    tools["record_finding"](
        investigation_id=inv, summary="claim 1 anticipated", status="decided", api_key=key_a
    )
    tools["record_ruled_out"](
        investigation_id=inv, direction="material swap", reason="too costly", api_key=key_a
    )
    tools["record_claim_provenance"](
        investigation_id=inv,
        claim="claim 1 anticipated",
        source="US1111",
        quote="the team receipt",
        stance="support",
        api_key=key_a,
    )

    # B resumes the investigation A opened.
    res = tools["recall_investigation"](investigation_id=inv, api_key=key_b)
    assert not _is_error(res), res
    assert any("claim 1 anticipated" in s for s in res["decided"])
    assert "US1111" in res["why"] and "the team receipt" in res["why"]

    res = tools["what_have_we_ruled_out"](investigation_id=inv, api_key=key_b)
    assert not _is_error(res), res
    assert [r["direction"] for r in res["ruled_out"]] == ["material swap"]

    # Provenance recall crosses members with the quote intact.
    res = tools["provenance_for"](investigation_id=inv, claim="claim 1 anticipated", api_key=key_b)
    assert not _is_error(res), res
    assert res["provenance"][0]["quote"] == "the team receipt"

    # The team listing surfaces A's investigation to B.
    res = tools["list_investigations"](api_key=key_b)
    assert not _is_error(res), res
    row = next((r for r in res["investigations"] if r["id"] == inv), None)
    assert row is not None and row["title"] == "Team FTO"
    assert row["finding_count"] == 1 and row["ruled_out_count"] == 1


@requires_db
def test_team_key_never_leaks_personal_memory(tools, conn):
    """Personal memory is invisible under a team key and vice versa (T3)."""
    team = _new_team_tenant()
    member = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    team_key = _seed_team_key(conn, team, member)
    personal_key = _seed_team_key(conn, member, member)  # personal: tenant == user

    tools["remember"](
        text="personal secret", namespace="default", thread_id="t1", api_key=personal_key
    )

    # The team key cannot see the member's personal memory — not even with
    # cross_scope, which now spans team members, not the member's person.
    res = tools["recall"](cross_scope=True, api_key=team_key)
    assert not _is_error(res), res
    assert all("personal secret" not in m["content"] for m in res["memories"])

    tools["remember"](
        text="team shared note", namespace="default", thread_id="t1", api_key=team_key
    )

    # The personal key cannot see the team memory either direction.
    res = tools["recall"](cross_scope=True, api_key=personal_key)
    assert not _is_error(res), res
    assert all(m["content"] != "team shared note" for m in res["memories"])


_REMOVED_MEMBER_INV = _new_investigation_id()


def _removed_member_call(tools: dict, name: str, key: str) -> dict:
    """One minimal valid call per tool (resolution fails before the body)."""
    inv = _REMOVED_MEMBER_INV
    calls = {
        "start_investigation": lambda: tools["start_investigation"](api_key=key),
        "record_finding": lambda: tools["record_finding"](
            investigation_id=inv, summary="s", api_key=key
        ),
        "record_ruled_out": lambda: tools["record_ruled_out"](
            investigation_id=inv, direction="d", api_key=key
        ),
        "record_claim_provenance": lambda: tools["record_claim_provenance"](
            investigation_id=inv, claim="c", api_key=key
        ),
        "recall_investigation": lambda: tools["recall_investigation"](
            investigation_id=inv, api_key=key
        ),
        "what_have_we_ruled_out": lambda: tools["what_have_we_ruled_out"](
            investigation_id=inv, api_key=key
        ),
        "provenance_for": lambda: tools["provenance_for"](
            investigation_id=inv, claim="c", api_key=key
        ),
        "redact_quote": lambda: tools["redact_quote"](
            investigation_id=inv, provenance_id=str(uuid.uuid4()), api_key=key
        ),
        "list_investigations": lambda: tools["list_investigations"](api_key=key),
        "remember": lambda: tools["remember"](text="x", api_key=key),
        "recall": lambda: tools["recall"](api_key=key),
        "forget": lambda: tools["forget"](memory_id=str(uuid.uuid4()), api_key=key),
        "recall_latest": lambda: tools["recall_latest"](api_key=key),
        "list_my_memory": lambda: tools["list_my_memory"](api_key=key),
        "search_memory": lambda: tools["search_memory"](query="q", api_key=key),
        "corpus_upload": lambda: tools["corpus_upload"](filename="f.txt", content="x", api_key=key),
        "corpus_parse": lambda: tools["corpus_parse"](document_id="d", api_key=key),
        "corpus_documents": lambda: tools["corpus_documents"](api_key=key),
        "search_corpus": lambda: tools["search_corpus"](query="q", api_key=key),
        "create_annotation": lambda: tools["create_annotation"](
            document_id="d", body="b", api_key=key
        ),
        "list_annotations": lambda: tools["list_annotations"](document_id="d", api_key=key),
        "delete_annotation": lambda: tools["delete_annotation"](
            annotation_id=str(uuid.uuid4()), api_key=key
        ),
        "list_my_teams": lambda: tools["list_my_teams"](api_key=key),
        "list_accessible_workspaces": lambda: tools["list_accessible_workspaces"](api_key=key),
        "index_projection_stats": lambda: tools["index_projection_stats"](api_key=key),
        "list_prompt_templates": lambda: tools["list_prompt_templates"](api_key=key),
        "create_prompt_template": lambda: tools["create_prompt_template"](
            name="template", prompt="prompt", api_key=key
        ),
        "update_prompt_template": lambda: tools["update_prompt_template"](
            template_id=str(uuid.uuid4()), name="template", prompt="prompt", api_key=key
        ),
        "delete_prompt_template": lambda: tools["delete_prompt_template"](
            template_id=str(uuid.uuid4()), api_key=key
        ),
    }
    return calls[name]()


def test_removed_member_gate_has_a_call_for_every_tool():
    """No-DB drift guard: every registered tool has a removed-member call."""
    stub = {name: (lambda **kw: kw) for name in TOOL_ORDER}
    for name in TOOL_ORDER:
        assert _removed_member_call(stub, name, "sk_am_x")["api_key"] == "sk_am_x"


@pytest.mark.parametrize("tool_name", list(TOOL_ORDER))
@requires_db
def test_removed_member_not_found_envelope_on_every_tool(tools, conn, tool_name):
    """Deleting the membership row kills the team key on the NEXT request for
    EVERY api_key tool (T4): the closed ``{'error': {'code': 'NOT_FOUND'}}``
    shape — never UNAUTHORIZED, never a silent success."""
    team = _new_team_tenant()
    member = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, member)
    team_key = _seed_team_key(conn, team, member)

    _remove_membership(conn, team, member)

    res = _removed_member_call(tools, tool_name, team_key)
    assert isinstance(res, dict), f"{tool_name} raised instead of failing closed"
    assert "error" in res, f"{tool_name} returned a silent success: {res!r}"
    assert res["error"]["code"] == "NOT_FOUND", res


@requires_db
def test_forget_owner_override_via_mcp_surfaces_and_audits(tools, conn):
    """Owner B forgets member A's team memory: success + owner_override, and
    the repo-emitted audit verb lands in the event log (design §4.6, T5)."""
    team = _new_team_tenant()
    author = f"u_{uuid.uuid4().hex[:12]}"
    owner = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, author)
    _seed_membership(conn, team, owner, role="owner")
    key_author = _seed_team_key(conn, team, author)
    key_owner = _seed_team_key(conn, team, owner)

    remembered = tools["remember"](
        text="A's outdated claim",
        namespace="default",
        thread_id="t1",
        api_key=key_author,
    )
    assert not _is_error(remembered), remembered

    res = tools["forget"](
        memory_id=remembered["memory_id"],
        namespace="default",
        thread_id="t1",
        api_key=key_owner,
    )
    assert not _is_error(res), res
    assert res["status"] == "forgotten"
    assert res.get("owner_override") is True

    verbs = [
        r.verb
        for r in conn.execute(
            sa.text("SELECT verb FROM agents_memory.investigation_events WHERE tenant = :t"),
            {"t": team},
        ).all()
    ]
    assert "memory_forgotten_owner_override" in verbs


@requires_db
def test_forget_non_owner_teammate_is_not_found(tools, conn):
    """A plain member attempting to forget another member's memory gets the
    ownership-404 — the owner override is owner-only (design §4.6, T5)."""
    team = _new_team_tenant()
    author = f"u_{uuid.uuid4().hex[:12]}"
    teammate = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team)
    _seed_membership(conn, team, author)
    _seed_membership(conn, team, teammate)
    key_author = _seed_team_key(conn, team, author)
    key_teammate = _seed_team_key(conn, team, teammate)

    remembered = tools["remember"](
        text="A's claim", namespace="default", thread_id="t1", api_key=key_author
    )
    assert not _is_error(remembered), remembered

    res = tools["forget"](
        memory_id=remembered["memory_id"],
        namespace="default",
        thread_id="t1",
        api_key=key_teammate,
    )
    assert _is_error(res, "NOT_FOUND")


@requires_db
def test_remember_strips_reserved_tag_keys(tools, api_key):
    """Caller tags cannot forge audit signal (T13): owner_override / actor_sub /
    any am_* key are stripped server-side before the repo sees them; ordinary
    tags pass through untouched."""
    res = tools["remember"](
        text="tagged note",
        namespace="default",
        thread_id="t1",
        tags={
            "owner_override": True,
            "actor_sub": "attacker",
            "am_forged_audit": "x",
            "legit": "keep",
        },
        api_key=api_key,
    )
    assert not _is_error(res), res

    res = tools["recall"](namespace="default", thread_id="t1", api_key=api_key)
    assert not _is_error(res), res
    tags = res["memories"][0]["tags"]
    assert "owner_override" not in tags
    assert "actor_sub" not in tags
    assert not any(k.startswith("am_") for k in tags)
    assert tags == {"legit": "keep"}


# --------------------------------------------------------------------------
# list_my_teams (M3, design §6): a personal key lists the caller's own
# memberships (team id, display name, role); a team key resolves the
# underlying user's teams; outsiders and removed members learn nothing (T2).
# The removed-member team key case rides the TOOL_ORDER-parametrized
# envelope test above.
# --------------------------------------------------------------------------


@requires_db
def test_list_my_teams_empty_for_user_without_memberships(tools, api_key):
    res = tools["list_my_teams"](api_key=api_key)
    assert not _is_error(res), res
    assert res["teams"] == []


@requires_db
def test_list_my_teams_returns_team_id_name_and_role(tools, conn, api_key):
    """Only the caller's own memberships appear, each with role and name;
    a team the caller is not in is invisible (T2 — no team-existence leak)."""
    team_a = _new_team_tenant()
    team_b = _new_team_tenant()
    hidden = _new_team_tenant()
    outsider = f"u_{uuid.uuid4().hex[:12]}"
    _seed_team(conn, team_a, display_name="Alpha")
    _seed_team(conn, team_b, display_name="Beta")
    _seed_team(conn, hidden, display_name="Hidden")
    _seed_membership(conn, team_a, USER, role="owner")
    _seed_membership(conn, team_b, USER, role="member")
    _seed_membership(conn, hidden, outsider, role="owner")

    res = tools["list_my_teams"](api_key=api_key)
    assert not _is_error(res), res
    by_team = {t["team_id"]: t for t in res["teams"]}
    assert set(by_team) == {team_a, team_b}
    assert by_team[team_a]["role"] == "owner"
    assert by_team[team_a]["display_name"] == "Alpha"
    assert by_team[team_b]["role"] == "member"
    assert by_team[team_b]["display_name"] == "Beta"

    # The outsider's personal key sees only their own team — USER's rows
    # never leak across identities.
    outsider_key = _seed_team_key(conn, outsider, outsider)  # personal key
    res = tools["list_my_teams"](api_key=outsider_key)
    assert not _is_error(res), res
    assert [t["team_id"] for t in res["teams"]] == [hidden]


@requires_db
def test_list_my_teams_under_team_key_resolves_underlying_user(tools, conn):
    """A team key lists the SAME rows the member's personal key would: the
    tool resolves ``WHERE user_id = identity.user``, so the membership
    exchange already passed for the calling team and no extra gate is
    needed (design doc is silent on team keys here; the uniform query is
    the natural reading and leaks nothing beyond the member's own rows)."""
    team = _new_team_tenant()
    other_team = _new_team_tenant()
    _seed_team(conn, team, display_name="Mine")
    _seed_team(conn, other_team, display_name="Also mine")
    _seed_membership(conn, team, USER)
    _seed_membership(conn, other_team, USER)
    team_key = _seed_team_key(conn, team, USER)

    res = tools["list_my_teams"](api_key=team_key)
    assert not _is_error(res), res
    assert {t["team_id"] for t in res["teams"]} == {team, other_team}


@requires_db
def test_list_my_teams_bad_key_is_unauthorized(tools):
    bogus, _ = generate_key()
    res = tools["list_my_teams"](api_key=bogus)
    assert _is_error(res, "UNAUTHORIZED")


def test_ns_scope_derives_shared_flag_from_identity():
    """The server's scope builders route through scope_for (design §4.4):
    shared is derived from the identity shape, never a caller parameter."""
    personal = _ns_scope(Identity(tenant="user_a", user="user_a"), "default", "t1")
    assert personal.shared is False
    team = _ns_scope(Identity(tenant="team_x", user="user_a"), "default", "t1")
    assert team.shared is True
    assert (team.tenant, team.user_id) == ("team_x", "user_a")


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
        lambda t, k: t["record_ruled_out"](
            investigation_id="i", direction="d", reason="r", api_key=k
        ),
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


# ---------------------------------------------------------------------------
# Exit disposal (REL-05) — the env-default build path must not leak pools.
# ---------------------------------------------------------------------------


class _ExitRepo:
    """Stand-in for the env-default MemoryRepo: records dispose()."""

    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


class _ExitIndex:
    """Stand-in for the env-default RagflowIndex: httpx-client-shaped."""

    def __init__(self, client) -> None:
        self._client = client


def _capture_exit_registration(monkeypatch) -> list:
    """Replace ``atexit.register`` with a recorder; return the recording list."""
    registered: list = []
    monkeypatch.setattr(server_mod.atexit, "register", lambda *args: registered.append(args))
    return registered


def test_default_build_registers_exit_disposal(monkeypatch):
    """build_server's env-default path owns its resources: one atexit hook that
    disposes the repo engine pool AND closes the index httpx connection pool.
    """
    repo = _ExitRepo()
    # spec=["close"] mirrors the real sync httpx.Client (close, no aclose);
    # a bare Mock would auto-create a phantom aclose and defeat the fallback.
    client = Mock(spec=["close"])
    index = _ExitIndex(client)
    monkeypatch.setattr(server_mod.MemoryRepo, "from_env", classmethod(lambda cls, **kw: repo))
    monkeypatch.setattr(server_mod.RagflowIndex, "from_env", classmethod(lambda cls: index))
    registered = _capture_exit_registration(monkeypatch)

    build_server()

    assert len(registered) == 1, "env-default build must register exactly one exit hook"
    assert repo.disposed is False
    client.close.assert_not_called()
    registered[0][0](*registered[0][1:])  # invoke the registered hook now
    assert repo.disposed is True, "exit hook must dispose the repo engine pool"
    client.close.assert_called_once_with()  # exit hook must close the httpx pool


def test_injected_build_registers_no_exit_disposal(monkeypatch):
    """An injected repo/index is caller-owned (tests dispose it themselves):
    building a server over it must NOT register a process-exit hook."""
    registered = _capture_exit_registration(monkeypatch)

    build_server(repo=_FakeRepo())

    assert registered == []


def test_exit_disposal_is_best_effort():
    """The exit hook never raises: no client on the index and a raising close
    are both swallowed (repo disposal still attempted)."""
    repo = _ExitRepo()
    client = Mock(spec=["close"])
    client.close.side_effect = RuntimeError("boom")
    server_mod._dispose_server_resources(repo, _ExitIndex(client))
    assert repo.disposed is True
    client.close.assert_called_once_with()

    # An index with no client at all (e.g. the unconfigured no-op) is fine too.
    server_mod._dispose_server_resources(repo, object())
