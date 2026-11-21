"""MCP general-memory tools: remember/recall/forget, windows, search, tags (moved from test_server.py)."""

from __future__ import annotations

import sqlalchemy as sa

from extensions.auth.apikey import generate_key
from extensions.memory._repo_test_support import as_owner
from extensions.memory._server_test_support import (
    _is_error,
    _new_investigation_id,
    _tool_fns,
    requires_db,
)
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import build_server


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

    res = tools["recall_memory"](
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 1
    assert res["memories"][0]["content"] == "always use pytest"

    res = tools["forget"](
        memory_id=memory_id,
        api_key=api_key,
    )
    assert not _is_error(res)
    assert res["status"] == "forgotten"

    res = tools["recall_memory"](
        namespace="defaults",
        thread_id="session-1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 0


@requires_db
def test_remember_replay_with_idempotency_key_is_one_memory(tools, api_key):  # MIFC-06
    first = tools["remember"](text="retry-safe note", thread_id="idem", idempotency_key="k-1", api_key=api_key)
    again = tools["remember"](text="retry-safe note", thread_id="idem", idempotency_key="k-1", api_key=api_key)
    assert not _is_error(first) and again["memory_id"] == first["memory_id"]
    assert len(tools["recall_memory"](thread_id="idem", api_key=api_key)["memories"]) == 1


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

    res = tools["list_memory_threads"](api_key=api_key)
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
    res = tools["recall_memory"](api_key=api_key)
    assert not _is_error(res)
    assert res["namespace"] in expected_content
    assert len(res["memories"]) == 1
    assert res["memories"][0]["content"] == expected_content[res["namespace"]]

    res2 = tools["list_memory_threads"](api_key=api_key)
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
    res = tools["recall_memory"](
        namespace="other",
        thread_id="t1",
        api_key=api_key,
    )
    assert not _is_error(res)
    assert len(res["memories"]) == 0


@requires_db
def test_recall_tool_since_until_validation_envelope(tools, api_key):
    res = tools["recall_memory"](namespace="defaults", since="not-a-date", api_key=api_key)
    assert _is_error(res, "VALIDATION_ERROR")
    res = tools["recall_memory"](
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

    res = tools["recall_memory"](namespace="default", thread_id="t1", api_key=api_key)
    assert [m["content"] for m in res["memories"]] == ["personal preference"]

    res = tools["recall_memory"](all_threads=True, api_key=api_key)
    assert not _is_error(res)
    assert {m["content"] for m in res["memories"]} == {
        "personal preference",
        "orchestrator episode",
    }

    other_plain, other_hash = generate_key()
    with as_owner(conn):  # seeds bypass RLS
        conn.execute(
            sa.text(
                """
                INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, status)
                VALUES (:h, :t, :u, 'active')
                """
            ),
            {"h": other_hash, "t": "u_other_user", "u": "u_other_user"},
        )
    res = tools["recall_memory"](all_threads=True, api_key=other_plain)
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
        "items",  # I18N-10: the coded twin of the axes
        "budget",
        "workspace_id",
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
    res = tools["list_memory_threads"](since="2020-01-01", api_key=api_key)
    assert not _is_error(res)
    assert len(res["summaries"]) == 1
    res = tools["list_memory_threads"](since="2999-01-01", api_key=api_key)
    assert not _is_error(res)
    assert res["summaries"] == []


@requires_db
def test_search_corpus_degraded_when_unconfigured(tools, api_key, monkeypatch):
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    res = tools["search_documents"](query="flange radial extension", top_k=2, api_key=api_key)
    assert not _is_error(res)
    assert "degraded" not in res and res["warnings"]
    assert res["results"] == []
    assert res["warnings"][-1]["code"] == "RAGFLOW_UNCONFIGURED" and "reason" not in res
    assert "mock" not in str(res).lower()  # no fabricated MOCK-DOC results anywhere
    assert res["query"] == "flange radial extension"


@requires_db
def test_search_corpus_degraded_when_dataset_given_but_no_ragflow_key(tools, api_key, monkeypatch):
    # dataset_id present but RAGFLOW_API_KEY absent -> honest degraded, not canned hits.
    monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
    res = tools["search_documents"](
        query="flange radial extension", top_k=2, dataset_id="some-dataset", api_key=api_key
    )
    assert not _is_error(res)
    assert "degraded" not in res and res["warnings"]
    assert res["results"] == []
    assert "mock" not in str(res).lower()


@requires_db
def test_search_memory_degraded_when_index_not_configured(tools, api_key):
    res = tools["search_memory"](query="pytest", top_k=3, api_key=api_key)
    assert not _is_error(res)
    assert "degraded" not in res and res["warnings"]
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
    indexed_tools = _tool_fns(mcp)
    res = indexed_tools["search_memory"](query="anticipated claim", api_key=api_key)
    assert not _is_error(res), res
    assert "degraded" not in res and "warnings" not in res
    assert len(res["results"]) == 1
    meta = res["results"][0]["metadata"]
    assert meta["event_id"] == "evt-42"
    assert meta["namespace"] == "investigation"
    assert meta["thread_id"] == inv


@requires_db
def test_list_investigations_defaults_to_investigation_namespace(tools, api_key):
    """De-noised listing: by default only real investigations surface.
    General-memory event groups (uuid5, title-less) stay hidden."""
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

    # The namespace argument is gone (P4-4); since 0.3.0 the MCP layer rejects it (test_server_schema.py).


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

    res = tools["recall_memory"](namespace="default", thread_id="t1", api_key=api_key)
    assert not _is_error(res), res
    tags = res["memories"][0]["tags"]
    assert "owner_override" not in tags
    assert "actor_sub" not in tags
    assert not any(k.startswith("am_") for k in tags)
    assert tags == {"legit": "keep"}
