"""The canonical MCP tool surface and the resolver test doubles.

The ``index_projection_stats`` MCP tool was retired in 0.3.0; the counters are
served by ``am admin index-stats`` only. No DB needed: the repo is stubbed.
"""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from unittest.mock import Mock

import pytest

from extensions.auth.apikey import AuthError, Identity
from extensions.custom_services.langchain_agent import app_routes_keys
from extensions.memory.server import TOOL_ORDER, KeyResolver, KeyResolverProtocol, build_server

# The canonical tool surface, pinned literally so drift in TOOL_ORDER fails loudly.
EXPECTED_TOOL_ORDER = (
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
    "search_memory",
    "upload_document",
    "parse_document",
    "list_documents",
    "search_documents",
    "create_annotation",
    "list_annotations",
    "delete_annotation",
    "list_workspaces",
    "list_prompt_templates",
    "create_prompt_template",
    "update_prompt_template",
    "delete_prompt_template",
)

class _AcceptAllResolver:
    """Stand-in KeyResolver: any presented key resolves to one identity."""

    def __init__(self, repo) -> None:
        self._repo = repo

    def resolve(self, presented_key: str | None) -> Identity:
        return Identity(tenant="u_stats", user="u_stats")

    def resolve_workspace(self, identity, workspace_id):
        return identity

    def resolve_principal(self, presented_key: str | None):  # pragma: no cover
        raise NotImplementedError


class _RejectAllResolver:
    def __init__(self, repo) -> None:
        self._repo = repo

    def resolve(self, presented_key: str | None) -> Identity:
        raise AuthError("malformed key", reason="bad_prefix")

    def resolve_workspace(self, identity, workspace_id):
        return identity


def test_tools_registered_in_canonical_order():
    mcp = build_server(repo=Mock())
    names = [t.name for t in asyncio.run(mcp.list_tools())]
    assert names == list(TOOL_ORDER)
    # Operator stats left MCP (`am admin index-stats`); the old tool name was retired in 0.3.0.
    assert "index_projection_stats" not in {t.name for t in mcp._tool_manager.list_tools()}
    assert names[-1] == "delete_prompt_template"
    assert EXPECTED_TOOL_ORDER == TOOL_ORDER


@pytest.mark.parametrize("cls", [_AcceptAllResolver, _RejectAllResolver, KeyResolver])
def test_resolver_doubles_conform_to_protocol(cls):
    assert isinstance(cls(None), KeyResolverProtocol)


def test_one_membership_check():
    src = inspect.getsource(KeyResolver._assert_membership)
    assert "teams.assert_membership(" in src and "SELECT" not in src
    keys_src = Path(app_routes_keys.__file__).read_text()
    assert "_assert_team_membership" not in keys_src and "teams.assert_membership(" in keys_src
