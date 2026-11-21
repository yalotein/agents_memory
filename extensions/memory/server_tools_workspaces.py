"""MCP tools 23-29: team/workspace discovery, index stats, prompt templates."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from . import prompt_templates
from .server_auth import (
    ToolDeps,
    _guard,
)
from .teams import list_teams_for_user

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the workspaces tools on ``mcp`` (order is load-bearing)."""

    # -- 23. list_my_teams (team discovery, design §6) ----------------------
    @mcp.tool(
        name="list_my_teams",
        description=(
            "Discover the teams your identity belongs to — each entry carries "
            "the team id, display name, and your role (owner|member). Call "
            "this to inspect membership before selecting a team workspace; "
            "under a team key it returns the "
            "same list for the underlying user. Only YOUR memberships are "
            "returned: a user with no teams gets an empty list, and team "
            "existence is never observable to outsiders (T2)."
        ),
    )
    def list_my_teams(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            # The discovery query keys on the authenticated user's sub — the
            # same rows a personal key of that user would return. Under a
            # team key the membership exchange in resolve() has already
            # passed for the calling team, so no extra gate is needed here.
            with deps.repo._connect() as conn:
                return {"teams": list_teams_for_user(conn, ident.user)}

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias)

    # -- 24. Accessible workspaces (personal + live team memberships) ------
    @mcp.tool(
        name="list_accessible_workspaces",
        description=(
            "List workspaces accessible through this credential. A personal key "
            "sees its personal workspace and joined teams; a team key sees only "
            "its authenticated team workspace. Each entry includes workspace_id and the already-bound "
            "RAGFlow dataset_id, if one exists. Use workspace_id on scope-bound "
            "tools to select a workspace; membership is rechecked on every call."
        ),
    )
    def list_accessible_workspaces(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._connect() as conn:
                teams = list_teams_for_user(conn, ident.user)
            find_dataset = getattr(deps.index, "find_dataset", None)
            personal_key = ident.tenant == ident.user
            workspaces = []
            if personal_key:
                workspaces.append({
                    "workspace_id": ident.user,
                    "name": "Personal",
                    "kind": "personal",
                    "role": "owner",
                    "dataset_id": find_dataset(ident.user) if callable(find_dataset) else None,
                })
            for team in teams:
                if not personal_key and team["team_id"] != ident.tenant:
                    continue
                workspaces.append({
                    "workspace_id": team["team_id"],
                    "name": team.get("display_name") or team["team_id"],
                    "kind": "team",
                    "role": team["role"],
                    "dataset_id": find_dataset(team["team_id"]) if callable(find_dataset) else None,
                })
            return {"current_workspace_id": ident.tenant, "workspaces": workspaces}

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias)

    # -- 25. index_projection_stats (operator stats, read-only) --------------
    @mcp.tool(
        name="index_projection_stats",
        description=(
            "Operator stats for the background RAGFlow semantic-index "
            "projection: status (disabled, unknown, busy, idle, degraded), enabled, "
            "pending, succeeded, failed, dropped, and cap. Idle means only "
            "that this process has no queued work; it does not certify that "
            "the external index is globally healthy. Read-only: it never "
            "mutates memory and never touches the corpus."
        ),
    )
    def index_projection_stats(
        api_key: str | None = None,
        key_alias: str | None = None,
    ) -> dict[str, Any]:
        # Auth/scope handling matches every neighboring tool: _guard resolves
        # the credential first (bad key -> closed UNAUTHORIZED envelope) and
        # maps a structured repo failure onto its own closed envelope. The
        # counters themselves are process-global backpressure state, so the
        # identity gates ACCESS but does not scope the numbers.
        return _guard(
            deps.resolver,
            lambda ident: deps.repo.index_projection_stats(),
            keyring=deps.keyring,
            api_key=api_key,
            key_alias=key_alias,
        )

    # -- 26-29. prompt template library ------------------------------------
    @mcp.tool(
        name="list_prompt_templates",
        description=(
            "List prompt templates in the authenticated personal or team scope. "
            "A team key sees shared team templates; a personal key sees only "
            "the caller's personal templates."
        ),
    )
    def list_prompt_templates(
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._connect() as conn:
                return prompt_templates.list_templates(conn, ident)

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="create_prompt_template",
        description=(
            "Create a reusable prompt template in the authenticated personal or "
            "team scope. Select it for a model-backed conversation with "
            "POST /agent and prompt_template_id."
        ),
    )
    def create_prompt_template(
        name: str,
        prompt: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.create_template(conn, ident, name, prompt)

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="update_prompt_template",
        description=(
            "Update a template you created. Team owners may also update any template in their team."
        ),
    )
    def update_prompt_template(
        template_id: str,
        name: str,
        prompt: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.update_template(
                    conn, ident, template_id, name=name, prompt=prompt
                )

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)

    @mcp.tool(
        name="delete_prompt_template",
        description=(
            "Delete a template you created. Team owners may also delete any template in their team."
        ),
    )
    def delete_prompt_template(
        template_id: str,
        api_key: str | None = None,
        key_alias: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.delete_template(conn, ident, template_id)

        return _guard(deps.resolver, _work, keyring=deps.keyring, api_key=api_key, key_alias=key_alias, workspace_id=workspace_id)
