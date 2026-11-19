"""DSN-down gate: an unreachable store yields MEMORY_STORE_UNAVAILABLE envelopes (moved from test_server.py)."""

from __future__ import annotations

import pytest

from extensions.auth.apikey import generate_key
from extensions.memory._server_test_support import (
    _is_error,
)
from extensions.memory.repo import MemoryRepo
from extensions.memory.server import build_server

# A clearly-unreachable DSN: localhost on a closed port -> connection refused on
# connect (no live DB involved, so these tests need no fixture and leave no rows).
_DEAD_URL = "postgresql+psycopg://am_app:nopass@127.0.0.1:1/postgres"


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
