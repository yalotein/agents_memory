"""MCP tools 22-26: workspace discovery and prompt templates (plus the index-stats alias)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from extensions.auth.apikey import Identity

from . import prompt_templates
from .server_auth import (
    SCOPE_SENTENCE,
    ToolDeps,
    register_alias,
)
from .teams import list_teams_for_user

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def _ragflow(deps: ToolDeps, ws: str, user: str) -> tuple[str | None, str]:
    """``(dataset_id, ragflow_status)`` of one workspace (contract §9, P10-6)."""
    index = deps.index
    if index is None or getattr(index, "is_noop", False):
        return None, "unavailable"
    tenants = getattr(index, "tenants", None)
    row = tenants.status_of(ws) if tenants is not None else None
    status = row.status if row else None
    if status == "active":  # the binding names the tenant's own dataset
        return deps.repo.bound_dataset_id(ws, user=user), "ready"
    find_dataset = getattr(index, "find_dataset", None)
    ds = find_dataset(ws) if callable(find_dataset) else None
    if status in ("retiring", "retired"):
        return ds, "unavailable"
    return ds, "ready" if ds and status != "migrating" else "preparing"


def register(mcp: FastMCP, deps: ToolDeps) -> None:
    """Register the workspaces tools on ``mcp`` (order is load-bearing)."""

    # -- 22. list_workspaces (personal + live team memberships) -------------
    @mcp.tool(
        name="list_workspaces",
        description=(
            "Use when choosing a workspace, first: lists the workspaces this key can use, with "
            "workspace_id, kind (personal or team), name, role, the default dataset_id, its "
            "datasets and is_default (used when workspace_id is omitted). Pass workspace_id to "
            "other tools to act there. A pinned key sees only its team."
        ),
    )
    def list_workspaces(
    ) -> dict[str, Any]:
        def _work(ident: Identity) -> dict[str, Any]:
            with deps.repo._connect(tenant=ident.tenant, user=ident.user) as conn:
                teams = list_teams_for_user(conn, ident.user)
            personal_key = ident.tenant == ident.user
            rows = [(ident.user, None, "personal", "owner")] if personal_key else []
            rows += [(t["team_id"], t.get("display_name") or t["team_id"], "team", t["role"])
                     for t in teams if personal_key or t["team_id"] == ident.tenant]
            datasets: dict[str, list[dict[str, Any]]] = {ws: [] for ws, *_ in rows}
            for d in deps.repo.workspace_datasets(list(datasets), user=ident.user):  # default first per workspace
                datasets[d["workspace_id"]].append(
                    {"dataset_id": d["dataset_id"], "name": d["name"], "is_default": d["is_default"]})
            workspaces = [{
                "workspace_id": ws,
                "name": name,
                "kind": kind,
                "role": role,
                "dataset_id": ds,
                "ragflow_status": status,
                "is_default": ws == ident.tenant,
                "datasets": datasets[ws],
            } for ws, name, kind, role in rows for ds, status in [_ragflow(deps, ws, ident.user)]]
            return {"current_workspace_id": ident.tenant, "workspaces": workspaces}

        return deps.guard(_work, scoped=False)

    def list_my_teams() -> dict[str, Any]:
        out = list_workspaces()
        if "error" in out:
            return out
        teams = [{"team_id": w["workspace_id"], "workspace_id": w["workspace_id"],
                  "display_name": w["name"], "role": w["role"]}
                 for w in out["workspaces"] if w["kind"] == "team"]
        return {"teams": teams, **({"warnings": out["warnings"]} if "warnings" in out else {})}

    register_alias(mcp, "list_accessible_workspaces", list_workspaces)
    register_alias(mcp, "list_my_teams", list_my_teams)

    # Operator stats left MCP (`am admin index-stats`); the old name answers for one release.
    def index_projection_stats(
    ) -> dict[str, Any]:
        # The identity gates ACCESS; the counters are process-global backpressure state.
        return deps.guard(
            lambda ident: deps.repo.index_projection_stats(),
            scoped=False,
        )

    register_alias(mcp, "index_projection_stats", index_projection_stats)

    # -- 23-26. prompt template library ------------------------------------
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
            with deps.repo._connect(tenant=ident.tenant, user=ident.user) as conn:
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
            with deps.repo._begin(tenant=ident.tenant, user=ident.user) as conn:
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
            with deps.repo._begin(tenant=ident.tenant, user=ident.user) as conn:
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
            with deps.repo._begin(tenant=ident.tenant, user=ident.user) as conn:
                return prompt_templates.delete_template(conn, ident, template_id)

        return deps.guard(_work, workspace_id)
