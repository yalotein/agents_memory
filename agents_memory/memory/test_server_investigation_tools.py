"""MCP investigation tools: happy paths, redaction and listing (moved from test_server.py)."""

from __future__ import annotations

import sqlalchemy as sa
from _repo_test_support import as_owner
from _server_test_support import (
    TENANT,
    USER,
    _is_error,
    _new_investigation_id,
    requires_db,
)

from agents_memory.auth.apikey import generate_key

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
        source_ref="US1234567B2",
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
        source_ref="US1234567B2",
        source_version="v1",
        source_title="Flange patent",
        source_metadata={"kind": "patent"},
        quote="...wherein the flange extends radially...",
        api_key=api_key,
    )
    assert not _is_error(res)
    with as_owner(conn):  # seeds bypass RLS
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
        source_ref="SRC-1",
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
        "workspace_id",
    }
    assert res["budget"]["used"] <= res["budget"]["limit"]
    assert "events" not in res and "timeline" not in res
    # NEW-067: items (the axes again as codes) only when a client asks, packed under the same budget.
    coded = tools["recall_investigation"](investigation_id=inv, with_items=True, api_key=api_key)
    assert {i["kind"] for i in coded["items"]["decided"]} == {
        "finding",
        "ruled_out",
    } and "items" in coded["budget"]["dropped"]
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
def test_recall_gives_each_gap_as_a_code_beside_its_line(tools, api_key):  # I-048 a, I18N-10
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    for summary in ("gap with no source", "gap with a contradicting source"):
        tools["record_finding"](
            investigation_id=inv, summary=summary, status="open", api_key=api_key
        )
    tools["record_claim_provenance"](
        investigation_id=inv,
        claim="gap with a contradicting source",
        source_ref="SRC-1",
        stance="contradict",
        api_key=api_key,
    )
    res = tools["recall_investigation"](
        investigation_id=inv, with_items=True, narrative=False, api_key=api_key
    )
    assert not _is_error(res)
    # The lines are the summaries alone: no English note is glued onto them. (Two findings
    # recorded together share a timestamp, so their order is not asserted.)
    assert sorted(res["still_open"]) == ["gap with a contradicting source", "gap with no source"]
    assert not any(
        note in repr([res["still_open"], res["what_matters_now"]])
        for note in ("provenance recorded", "contradicting evidence")
    )
    # Each gap is a code beside its summary, in the order of its line.
    coded_gaps = res["items"]["still_open"]
    assert [i["summary"] for i in coded_gaps] == res["still_open"]
    assert {i["summary"]: i["gap"] for i in coded_gaps} == {
        "gap with no source": "no_provenance",
        "gap with a contradicting source": "weak_evidence",
    }


@requires_db
def test_recall_investigation_narrative_false_skips_the_model(tools, api_key, monkeypatch):
    # A configured model that refuses at once: the default asks it (and falls back), false does not.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-model-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_finding"](investigation_id=inv, summary="a", status="open", api_key=api_key)
    asked = tools["recall_investigation"](investigation_id=inv, api_key=api_key)
    assert [w["code"] for w in asked["warnings"]] == ["NARRATIVE_FALLBACK"]
    plain = tools["recall_investigation"](investigation_id=inv, narrative=False, api_key=api_key)
    assert not _is_error(plain) and "warnings" not in plain


@requires_db
def test_what_have_we_ruled_out_happy_path(tools, api_key):
    inv = _new_investigation_id()
    tools["start_investigation"](investigation_id=inv, api_key=api_key)
    tools["record_ruled_out"](
        investigation_id=inv, direction="path A", reason="r1", api_key=api_key
    )
    res = tools["list_ruled_out"](investigation_id=inv, api_key=api_key)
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
        source_ref="US7654321B1",
        quote="the exact quote",
        stance="support",
        api_key=api_key,
    )
    res = tools["get_provenance"](investigation_id=inv, claim="claim Q", api_key=api_key)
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
        source_ref="US1234567B2",
        quote="the sensitive passage text",
        stance="contradict",
        api_key=api_key,
    )
    pid = res["provenance_id"]

    res = tools["redact_quote"](investigation_id=inv, provenance_id=pid, api_key=api_key)
    assert not _is_error(res), res
    assert res["redacted"] is True

    res = tools["get_provenance"](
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
        source_ref="S",
        quote="A quote",
        stance="support",
        api_key=api_key,
    )["provenance_id"]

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

    res = tools["redact_quote"](investigation_id=inv, provenance_id=pid, api_key=other_plain)
    assert _is_error(res, "NOT_FOUND")
    # A's quote survives the cross-user attempt.
    res = tools["get_provenance"](investigation_id=inv, claim="c", api_key=api_key)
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
def test_list_tools_page_with_limit_and_cursor(tools, api_key):
    inv = _new_investigation_id()
    for i in range(3):
        started = _new_investigation_id() if i else inv
        tools["start_investigation"](investigation_id=started, api_key=api_key)
        tools["record_ruled_out"](investigation_id=inv, direction=f"path {i}", api_key=api_key)
        tools["remember"](text=f"note {i}", thread_id=f"t{i}", api_key=api_key)
    for name, key, args in (
        ("list_investigations", "investigations", {}),
        ("list_ruled_out", "ruled_out", {"investigation_id": inv}),
        ("list_memory_threads", "summaries", {}),
    ):
        first = tools[name](limit=2, api_key=api_key, **args)
        rest = tools[name](limit=2, cursor=first["next_cursor"], api_key=api_key, **args)
        assert len(first[key]) == 2 and first["next_cursor"], name
        assert len(rest[key]) == 1 and rest["next_cursor"] is None, name
        assert rest[key][0] not in first[key], name
        assert _is_error(tools[name](limit=0, api_key=api_key, **args)), name
        assert _is_error(tools[name](cursor="!!", api_key=api_key, **args)), name
