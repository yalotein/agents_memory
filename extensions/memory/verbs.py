"""The single verb registry: one row per operation, read by MCP, HTTP, CLI and Skill.

Ids follow the interface contract section 5. ``mcp`` is the registered MCP tool
name (``None`` for control-plane operations served only over HTTP/CLI); the
order of MCP rows IS the ``tools/list`` registration order. Argument specs are
derived from the live MCP input schemas, so no surface keeps its own copy.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class Verb:
    id: str
    mcp: str | None
    cli_path: str | None
    positionals: tuple[str, ...] = ()  # "x?" optional, "x..." variadic
    aliases: tuple[str, ...] = ()  # retired MCP names, hidden but callable
    destructive: bool = False

    @property
    def skill(self) -> str | None:
        return self.mcp.replace("_", "-") if self.mcp else None

    @property
    def http_rpc(self) -> bool:
        return self.mcp is not None


@dataclass(frozen=True)
class ArgSpec:
    name: str
    kind: Literal["string", "integer", "number", "boolean", "object", "array"]
    required: bool
    enum: tuple[str, ...] = ()
    default: Any = None
    description: str = ""


def _v(id: str, mcp: str | None, cli: str, pos: str = "", destructive: bool = False,
       aliases: tuple[str, ...] = ()) -> Verb:
    return Verb(id, mcp, cli, tuple(p.strip() for p in pos.split(",") if p.strip()), aliases, destructive)


VERBS: tuple[Verb, ...] = (
    # MCP verbs, in registration order (memory verbs first, retrieval after).
    _v("investigations.start", "start_investigation", "investigations start"),
    _v("findings.record", "record_finding", "findings add", "investigation_id"),
    _v("ruled_out.record", "record_ruled_out", "ruled-out add", "investigation_id"),
    _v("provenance.record", "record_claim_provenance", "provenance add", "investigation_id"),
    _v("investigations.recall", "recall_investigation", "investigations recall", "investigation_id"),
    _v("ruled_out.list", "list_ruled_out", "ruled-out list", "investigation_id",
       aliases=("what_have_we_ruled_out",)),
    _v("provenance.get", "get_provenance", "provenance list", "investigation_id",
       aliases=("provenance_for",)),
    _v("provenance.redact", "redact_quote", "provenance redact", "investigation_id, provenance_id", True),
    _v("investigations.list", "list_investigations", "investigations list"),
    _v("memory.remember", "remember", "memory remember", "text"),
    _v("memory.recall", "recall_memory", "memory recall", aliases=("recall", "recall_latest")),
    _v("memory.forget", "forget", "memory forget", "memory_id", True),
    _v("memory.threads", "list_memory_threads", "memory threads", aliases=("list_my_memory",)),
    _v("memory.search", "search_memory", "memory search", "query"),
    _v("documents.upload", "upload_document", "documents upload", "file", aliases=("corpus_upload",)),
    _v("documents.parse", "parse_document", "documents parse", "document_id", aliases=("corpus_parse",)),
    _v("documents.list", "list_documents", "documents list", aliases=("corpus_documents",)),
    _v("documents.search", "search_documents", "documents search", "query", aliases=("search_corpus",)),
    _v("annotations.create", "create_annotation", "annotations add", "document_id"),
    _v("annotations.list", "list_annotations", "annotations list", "document_id?"),
    _v("annotations.delete", "delete_annotation", "annotations delete", "annotation_id", True),
    _v("workspaces.list", "list_workspaces", "workspaces list",
       aliases=("list_accessible_workspaces", "list_my_teams")),
    # Operator stats left MCP; the old tool name stays as a hidden alias for one release.
    _v("admin.index_stats", None, "admin index-stats", aliases=("index_projection_stats",)),
    _v("prompts.list", "list_prompt_templates", "prompts list"),
    _v("prompts.create", "create_prompt_template", "prompts create", "name"),
    _v("prompts.update", "update_prompt_template", "prompts update", "template_id"),
    _v("prompts.delete", "delete_prompt_template", "prompts delete", "template_id", True),
    # Control plane (HTTP /am/v1 and CLI only).
    _v("auth.login", None, "auth login"),
    _v("auth.logout", None, "auth logout", destructive=True),
    _v("auth.whoami", None, "auth whoami"),
    _v("admin.users.create", None, "admin users create"),
    _v("admin.users.disable", None, "admin users disable", destructive=True),
    _v("admin.users.reset_password", None, "admin users reset-password"),
    _v("keys.list", None, "keys list"),
    _v("keys.create", None, "keys create"),
    _v("keys.revoke", None, "keys revoke", "key_id...", True),
    _v("keys.rotate", None, "keys rotate", "key_id"),
    _v("workspaces.use", None, "workspaces use", "workspace_id"),
    _v("datasets.list", None, "datasets list"),
    _v("datasets.create", None, "datasets create", "name"),
    _v("datasets.update", None, "datasets rename", "dataset_id, name"),
    _v("datasets.delete", None, "datasets delete", "dataset_id", True),
    _v("teams.create", None, "teams create", "name"),
    _v("teams.list", None, "teams list"),
    _v("teams.show", None, "teams show", "team_id"),
    _v("teams.delete", None, "teams delete", "team_id", True),
    _v("members.leave", None, "teams leave", "team_id", True),
    _v("teams.transfer", None, "teams transfer", "team_id, user_id", True),
    _v("members.list", None, "teams members list", "team_id"),
    _v("members.add", None, "teams members add", "team_id, user"),
    _v("members.update_role", None, "teams members role", "team_id, user_id, role"),
    _v("members.remove", None, "teams members remove", "team_id, user_id", True),
    _v("invites.create", None, "teams invites create", "team_id, user_id"),
    _v("invites.list", None, "teams invites list", "team_id?"),
    _v("invites.revoke", None, "teams invites revoke", "team_id, invite_id"),
    _v("invites.accept", None, "teams invites accept", "invite_id"),
    _v("invites.decline", None, "teams invites decline", "invite_id"),
    _v("retention.show", None, "teams retention show", "team_id"),
    _v("retention.set", None, "teams retention set", "team_id, days"),
    # Destructive except with --dry-run (the CLI decides).
    _v("retention.run", None, "teams retention run", "team_id", True),
    _v("mcp.serve", None, "mcp serve"),
)

TOOL_ORDER: tuple[str, ...] = tuple(v.mcp for v in VERBS if v.mcp)
# Hidden MCP name -> what to use instead: the canonical tool, or the CLI command when the verb left MCP.
ALIASES: dict[str, str] = {a: v.mcp or f"am {v.cli_path}" for v in VERBS for a in v.aliases}
CREDENTIAL_ARGS = frozenset({"api_key", "key_alias"})
_BY_MCP = {n: v for v in VERBS for n in (v.mcp, *v.aliases) if n}


def by_mcp(name: str) -> Verb:
    """Return the verb for a canonical or alias MCP name; KeyError otherwise."""
    return _BY_MCP[name]


@functools.cache
def _schemas() -> dict[str, dict[str, Any]]:
    from .server import build_server  # server imports TOOL_ORDER from here

    # Synchronous accessor: arg_specs must also work inside a running event loop.
    return {t.name: t.parameters for t in build_server(repo=object())._tool_manager.list_tools()}


@functools.cache
def arg_specs(mcp: str) -> tuple[ArgSpec, ...]:
    """Arguments of one MCP tool from its live input schema, minus credentials."""
    schema = _schemas()[by_mcp(mcp).mcp]
    required = set(schema.get("required", ()))
    specs = []
    for name, prop in schema.get("properties", {}).items():
        if name in CREDENTIAL_ARGS:
            continue
        branch = next((b for b in prop.get("anyOf", ()) if b.get("type") != "null"), prop)
        specs.append(ArgSpec(
            name, branch.get("type", "string"), name in required, tuple(branch.get("enum", ())),
            prop.get("default"), prop.get("description", "")))
    return tuple(specs)


def tool_result(result: Any) -> dict[str, Any]:
    """Unwrap a FastMCP call result to its structured dictionary."""
    # FastMCP returns (content, structuredContent) for typed dictionary tools.
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if isinstance(result, dict):
        return result
    raise RuntimeError("memory tool did not return a structured result")
