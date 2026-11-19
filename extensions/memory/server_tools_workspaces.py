"""MCP tools 23-29: team/workspace discovery, index stats, prompt templates."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from . import prompt_templates
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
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
            "Use when checking which teams you belong to: returns each team id, name and your "
            "role (owner or member). Only your own memberships are returned."
        ),
    )
    def list_my_teams(
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            # The discovery query keys on the authenticated user's sub — the
            # same rows a personal key of that user would return. Under a
            # team key the membership exchange in resolve() has already
            # passed for the calling team, so no extra gate is needed here.
            with deps.repo._connect() as conn:
                return {"teams": list_teams_for_user(conn, ident.user)}

        return deps.guard(_work, scoped=False)

    # -- 24. Accessible workspaces (personal + live team memberships) ------
    @mcp.tool(
        name="list_accessible_workspaces",
        description=(
            "Use when choosing a workspace, first: lists the workspaces this key can use, with "
            "workspace_id, kind (personal or team), role and the bound dataset_id. Pass "
            "workspace_id to other tools to act there. A pinned key sees only its team."
        ),
    )
    def list_accessible_workspaces(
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
                    "name": None,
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

        return deps.guard(_work, scoped=False)

    # -- 25. index_projection_stats (operator stats, read-only) --------------
    @mcp.tool(
        name="index_projection_stats",
        description=(
            "Use when diagnosing search freshness: returns this process's search-index queue "
            "counters (status, enabled, pending, succeeded, failed, dropped, cap). Idle means no "
            "queued work here, not that the external index is healthy. Read-only."
        ),
    )
    def index_projection_stats(
    ) -> dict[str, Any]:
        # Auth/scope handling matches every neighboring tool: _guard resolves
        # the credential first (bad key -> closed UNAUTHORIZED envelope) and
        # maps a structured repo failure onto its own closed envelope. The
        # counters themselves are process-global backpressure state, so the
        # identity gates ACCESS but does not scope the numbers.
        return deps.guard(
            lambda ident: deps.repo.index_projection_stats(),
            scoped=False,
        )

    # -- 26-29. prompt template library ------------------------------------
    @mcp.tool(
        name="list_prompt_templates",
        description=(
            "Use when picking a reusable prompt: lists the prompt templates in the workspace. "
            + SCOPE_SENTENCE
        ),
    )
    def list_prompt_templates(
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._connect() as conn:
                return prompt_templates.list_templates(conn, ident)

        return deps.guard(_work, workspace_id)

    @mcp.tool(
        name="create_prompt_template",
        description=(
            "Use when a prompt should be reusable: saves a named prompt template in the "
            "workspace. "
            + SCOPE_SENTENCE
        ),
    )
    def create_prompt_template(
        name: str,
        prompt: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.create_template(conn, ident, name, prompt)

        return deps.guard(_work, workspace_id)

    @mcp.tool(
        name="update_prompt_template",
        description=(
            "Use when changing a template you created; team owners may update any template in "
            "their team. "
            + SCOPE_SENTENCE
        ),
    )
    def update_prompt_template(
        template_id: str,
        name: str,
        prompt: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.update_template(
                    conn, ident, template_id, name=name, prompt=prompt
                )

        return deps.guard(_work, workspace_id)

    @mcp.tool(
        name="delete_prompt_template",
        description=(
            "Irreversible. Use when removing a template you created; team owners may delete any "
            "template in their team. "
            + SCOPE_SENTENCE
        ),
    )
    def delete_prompt_template(
        template_id: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._begin() as conn:
                return prompt_templates.delete_template(conn, ident, template_id)

        return deps.guard(_work, workspace_id)
