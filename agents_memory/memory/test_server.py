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
  * Per-tool happy paths, team isolation, the removed-member gate and the
    DSN-down gate live in the sibling ``test_server_*`` modules; shared
    helpers are in ``_server_test_support`` and fixtures in ``conftest.py``.
  * **auth-fail** — a missing / bad-prefix / unknown / revoked key returns the
    closed ``UNAUTHORIZED`` envelope and never touches the store.
  * **bad-args** — invalid arguments return the closed ``VALIDATION_ERROR``
    envelope (not a raw traceback).
  * **cross-user isolation** — identity comes from the key; a second user
    cannot read the first user's investigations.
  * **exit disposal (REL-05)** — the env-default build path registers exactly
    one ``atexit`` hook disposing the repo engine pool and the index httpx
    pool; injected (test-owned) repos register nothing; the hook is
    best-effort (no client / raising close tolerated).
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from unittest.mock import Mock

import sqlalchemy as sa
from _repo_test_support import as_owner
from _server_test_support import (
    TENANT,
    USER,
    _FakeRepo,
    _is_error,
    _new_investigation_id,
    _tool_names,
    requires_db,
)

from agents_memory.auth.apikey import Identity, generate_key
from agents_memory.memory import server as server_mod
from agents_memory.memory.server import TOOL_ORDER, _ns_scope, build_server

# --------------------------------------------------------------------------
# Tool ordering — no DB needed (memory verbs first; search_corpus last).
# --------------------------------------------------------------------------


def test_server_modules_stay_under_500_lines_and_order_is_unchanged():
    for path in Path(server_mod.__file__).parent.glob("server*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    names = [t.name for t in asyncio.run(build_server(repo=object()).list_tools())]
    assert names == list(TOOL_ORDER) and len(names) == 26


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
        "list_ruled_out",
        "get_provenance",
        "redact_quote",
        "list_investigations",
        "remember",
        "recall_memory",
        "forget",
        "list_memory_threads",
    ]
    # All memory verbs appear, in order, before anything else.
    assert names[: len(memory_verbs)] == memory_verbs

    # Order invariants; TOOL_ORDER in server.py is the single source of order.
    assert len(set(names)) == len(names) == 26
    assert names.index("search_documents") < names.index("create_annotation")
    assert names.index("delete_annotation") < names.index("list_workspaces")
    assert names[-1] == "delete_prompt_template"
    assert names.count("search_memory") == 1
    assert names.count("search_documents") == 1
    for verb in ("upload_document", "parse_document", "list_documents"):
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
    # MIFC-12: one field alone keeps the other; neither is a VALIDATION_ERROR.
    renamed = tools["update_prompt_template"](
        template_id=template_id, name="Renamed", api_key=api_key
    )
    assert (renamed["name"], renamed["prompt"]) == (
        "Renamed",
        "Return a short answer with citations.",
    )
    assert _is_error(
        tools["update_prompt_template"](template_id=template_id, api_key=api_key),
        "VALIDATION_ERROR",
    )
    deleted = tools["delete_prompt_template"](template_id=template_id, api_key=api_key)
    assert deleted == {
        "template_id": template_id,
        "deleted": True,
        "already_deleted": False,
        "owner_override": False,
        "workspace_id": USER,
    }
    assert tools["list_prompt_templates"](api_key=api_key)["templates"] == []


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

    # A sees their own investigation...
    res = tools["list_investigations"](api_key=api_key)
    assert not _is_error(res)
    assert [r["id"] for r in res["investigations"]] == [inv_a]
    # ...and B's key lists nothing at all — no leak of id, title, or counts.
    res = tools["list_investigations"](api_key=other_plain)
    assert not _is_error(res)
    assert res["investigations"] == []


def test_ns_scope_derives_shared_flag_from_identity():
    """The server's scope builders route through scope_for (design §4.4):
    shared is derived from the identity shape, never a caller parameter."""
    personal = _ns_scope(Identity(tenant="user_a", user="user_a"), "default", "t1")
    assert personal.shared is False
    team = _ns_scope(Identity(tenant="team_x", user="user_a"), "default", "t1")
    assert team.shared is True
    assert (team.tenant, team.user_id) == ("team_x", "user_a")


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
    server_mod.dispose_server_resources(repo, _ExitIndex(client))
    assert repo.disposed is True
    client.close.assert_called_once_with()

    # An index with no client at all (e.g. the unconfigured no-op) is fine too.
    server_mod.dispose_server_resources(repo, object())
