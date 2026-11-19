"""The ``index_projection_stats`` MCP tool (operator stats surface).

Exposes the repo's projection state and counters through
the same auth choke point (``_guard``) as every other tool: a bad key yields
the closed ``UNAUTHORIZED`` envelope and the repo method is never reached;
a structured repo failure maps to its own closed envelope. No DB needed —
the resolver and repo are stubbed.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from unittest.mock import Mock

import pytest

from extensions.auth.apikey import AuthError, Identity
from extensions.custom_services.langchain_agent import app_routes_keys
from extensions.memory import server as server_mod
from extensions.memory.keyring import Keyring
from extensions.memory.server import TOOL_ORDER, KeyResolver, KeyResolverProtocol, build_server
from scripts.ci.smoke_live_stdio import EXPECTED_TOOL_ORDER

_COUNTERS = {
    "status": "degraded",
    "enabled": 1,
    "pending": 3,
    "succeeded": 2,
    "failed": 1,
    "dropped": 1,
    "cap": 1000,
}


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


def _server_with_counters_repo(monkeypatch, resolver_cls, **build_kwargs):
    repo = Mock()
    repo.index_projection_stats.return_value = dict(_COUNTERS)
    monkeypatch.setattr(server_mod, "KeyResolver", resolver_cls)
    mcp = build_server(repo=repo, **build_kwargs)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    return repo, tools["index_projection_stats"]


def test_tools_registered_in_canonical_order():
    mcp = build_server(repo=Mock())
    names = [t.name for t in mcp._tool_manager.list_tools()]
    assert names == list(TOOL_ORDER)
    assert names.count("index_projection_stats") == 1
    assert names[-1] == "delete_prompt_template"
    assert EXPECTED_TOOL_ORDER == TOOL_ORDER


def test_tool_returns_repo_counters(monkeypatch):
    repo, tool = _server_with_counters_repo(monkeypatch, _AcceptAllResolver)

    res = tool(api_key="sk_am_anything")

    assert res == _COUNTERS
    repo.index_projection_stats.assert_called_once_with()


def test_tool_enforces_auth_before_touching_repo(monkeypatch):
    repo, tool = _server_with_counters_repo(monkeypatch, _RejectAllResolver)

    res = tool(api_key="not-a-key")

    assert res["error"]["code"] == "UNAUTHORIZED"
    assert res["error"]["details"]["reason"] == "bad_prefix"
    repo.index_projection_stats.assert_not_called()


def test_tool_missing_key_is_closed_unauthorized(monkeypatch):
    repo, tool = _server_with_counters_repo(monkeypatch, _RejectAllResolver)

    res = tool()

    assert res["error"]["code"] == "UNAUTHORIZED"
    repo.index_projection_stats.assert_not_called()


def test_tool_repo_failure_maps_to_closed_envelope(monkeypatch):
    from extensions.memory.errors import MemoryError, MemoryErrorCode

    repo = Mock()
    repo.index_projection_stats.side_effect = MemoryError(
        "store gone", code=MemoryErrorCode.MEMORY_STORE_UNAVAILABLE
    )
    monkeypatch.setattr(server_mod, "KeyResolver", _AcceptAllResolver)
    mcp = build_server(repo=repo)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    res = tools["index_projection_stats"](api_key="sk_am_x")

    assert res["error"]["code"] == "MEMORY_STORE_UNAVAILABLE"


@pytest.mark.parametrize("name", ["api_key", "key_alias"])
def test_tool_accepts_standard_credential_arguments(monkeypatch, name):
    # A real ring mapping the presented alias, so _presented_key resolves it.
    _repo, tool = _server_with_counters_repo(
        monkeypatch,
        _AcceptAllResolver,
        keyring=Keyring({"presented": "sk_am_alias_key"}),
    )

    res = tool(**{name: "presented"})

    assert res == _COUNTERS


@pytest.mark.parametrize("cls", [_AcceptAllResolver, _RejectAllResolver, KeyResolver])
def test_resolver_doubles_conform_to_protocol(cls):
    assert isinstance(cls(None), KeyResolverProtocol)


def test_one_membership_check():
    src = inspect.getsource(KeyResolver._assert_membership)
    assert "teams.assert_membership(" in src and "SELECT" not in src
    keys_src = Path(app_routes_keys.__file__).read_text()
    assert "_assert_team_membership" not in keys_src and "teams.assert_membership(" in keys_src
