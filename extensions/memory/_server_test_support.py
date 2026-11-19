"""Shared helpers for the ``test_server*`` modules (moved from test_server.py).

Seeds write inside the caller's rolled-back connection; nothing is committed.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable

import sqlalchemy as sa

from extensions.auth.apikey import AuthError, generate_key
from extensions.memory._repo_test_support import requires_db
from extensions.memory.envelope import auth_envelope
from extensions.memory.error_catalog import hint
from extensions.memory.errors import MemoryError
from extensions.memory.server import TOOL_ORDER
from extensions.memory.server_auth import acting_as

__all__ = ["TOOL_ORDER", "requires_db"]

# Identities are self-consistent (tenant == user): the 0005 api_keys
# shared-scope trigger rejects any other non-team key. The cross-user
# isolation tests seed a second self-consistent identity ("u_other_user")
# whose tenant differs from TENANT's, preserving the isolation semantics.
TENANT = "u_server_test"
USER = TENANT


class _FakeRepo:
    """A stand-in repo so the server can be built without a live DSN.

    Tool registration never touches the repo (the repo is only used inside a
    tool *call*), so the ordering assertions need no database at all.
    """


def _tool_names(mcp) -> list[str]:
    return [t.name for t in mcp._tool_manager.list_tools()]


def _tool_fns(mcp) -> dict[str, Callable]:
    """Tool callables that still take ``api_key=`` (and a now-ignored ``dataset_id=``).

    The key is resolved like an authenticating transport would, and the tool runs
    under ``acting_as`` that identity; without a key the tool sees no identity.
    """

    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def call(*args, api_key: str | None = None, dataset_id: str | None = None, **kwargs):
            if api_key is None:
                return fn(*args, **kwargs)
            try:
                identity = mcp.resolver.resolve(api_key)
            except AuthError as exc:
                envelope = auth_envelope(exc)
                envelope["error"]["details"]["hint"] = hint("UNAUTHORIZED", "en")
                return envelope
            except MemoryError as exc:
                return exc.to_envelope()
            with acting_as(identity):
                return fn(*args, **kwargs)

        return call

    return {t.name: wrap(t.fn) for t in mcp._tool_manager.list_tools()}


class _StubIndex:
    """RAGFlow stand-in only: maps tenant -> bound dataset id (repo stays real)."""

    is_noop = False

    def __init__(self, datasets: dict[str, str]) -> None:
        self.find_dataset = datasets.get
        self.ensure_dataset = datasets.get


def _new_investigation_id() -> str:
    return str(uuid.uuid4())


def _is_error(result: dict, code: str | None = None) -> bool:
    if "error" not in result:
        return False
    if code is not None:
        return result["error"]["code"] == code
    return True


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
        "list_annotations": lambda: tools["list_annotations"](api_key=key),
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
