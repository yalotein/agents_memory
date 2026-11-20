"""The `dataset` scope: the dataset PUT strip and the web-crawl upload deny."""

from __future__ import annotations

import json
import re

from fastapi import Request

from extensions.memory.errors import invalid_field

from .policy import ScopeResult, gateway_error


def ragflow_auth(session: dict) -> dict[str, str]:
    """The upstream bearer: always the workspace's own token (``tenant_tokens.WorkspaceRoute``)."""
    return {"Authorization": f"Bearer {session['route'].token}"}


def _query_values(request: Request, key: str) -> list[str]:
    """Every value of a repeated key, plain and bracketed (`key=` and `key[]=`)."""
    return request.query_params.getlist(key) + request.query_params.getlist(f"{key}[]")


async def json_body(request: Request):
    """The parsed JSON body, or ``None`` when there is no valid JSON body."""
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        return None


async def authorize_dataset(state, request: Request, session: dict, match: re.Match) -> ScopeResult:
    # The tenant holds only this workspace's datasets: RAGFlow scopes the id, no pin is needed.
    dataset_id = match.group("dataset_id")
    api_path = match.string
    if request.method == "PUT" and api_path == f"/datasets/{dataset_id}":
        body = await json_body(request)
        if not isinstance(body, dict):
            raise invalid_field("body", "json_object")
        # The name binds the dataset to its workspace; permission would share it outside;
        # connectors would link a (denied-family) data-source connector and sync it in.
        body = {k: v for k, v in body.items() if k not in {"name", "permission", "connectors"}}
        return ScopeResult(True, body=json.dumps(body).encode("utf-8"))
    if (
        request.method == "POST"
        and api_path == f"/datasets/{dataset_id}/documents"
        and any(value.strip().lower() == "web" for value in _query_values(request, "type"))
    ):
        # `type=web` makes RAGFlow fetch an arbitrary URL server-side (SSRF).
        return ScopeResult(False, response=gateway_error(request, "ROUTE_NOT_ALLOWED"))
    return ScopeResult(True)
