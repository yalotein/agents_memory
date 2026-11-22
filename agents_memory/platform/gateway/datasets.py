"""The `dataset` scope: the dataset PUT strip, the web-crawl upload deny, Postgres dataset names
shown inside RAGFlow, and the dataset preparation that opens a workspace (or one of its datasets)."""

from __future__ import annotations

import json
import re
from urllib.parse import quote

from fastapi import Request

from agents_memory.memory.error_catalog import DEFAULT_DATASET_NAME, Lang
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .policy import ScopeResult, gateway_error, read_json
from .sessions import (
    WORKSPACE_COOKIE,
    WorkspaceSession,
    credential_for,
    ends_session_on_401,
    platform_json,
)


def ragflow_auth(session: dict) -> dict[str, str]:
    """The upstream bearer: always the workspace's own token (``tenant_tokens.WorkspaceRoute``)."""
    return {"Authorization": f"Bearer {session['route'].token}"}


def _query_values(request: Request, key: str) -> list[str]:
    """Every value of a repeated key, plain and bracketed (`key=` and `key[]=`)."""
    return request.query_params.getlist(key) + request.query_params.getlist(f"{key}[]")


async def json_body(request: Request):
    """The parsed JSON body, or ``None`` when there is no valid JSON body."""
    try:
        return await read_json(request)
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


async def dataset_names(
    state, request: Request, session: WorkspaceSession
) -> dict[str, str | None]:
    """``dataset_id -> Postgres name`` (``None`` for the default) of the session's workspace.

    Fetched live for every rewritten response; a platform error raises (503 in RAGFlow's shape)."""
    session_id = request.cookies.get(WORKSPACE_COOKIE, "")
    path = f"/am/v1/workspaces/{quote(session['workspace_id'], safe='')}/datasets"
    listing = await ends_session_on_401(
        state,
        session_id,
        platform_json(state, "GET", path, credential_for(state, session_id, session)),
    )
    datasets = listing.get("datasets") if isinstance(listing, dict) else None
    if not isinstance(datasets, list):
        raise MemoryError(
            code=MemoryErrorCode.STORE_UNAVAILABLE, details={"reason": "dataset_names_failed"}
        )
    return {
        d["dataset_id"]: d.get("name")
        for d in datasets
        if isinstance(d, dict) and d.get("dataset_id")
    }


def rewrite_dataset_names(payload: dict, names: dict[str, str | None], lang: Lang) -> dict:
    """Set ``name`` of every dataset in ``data`` (list or one object) whose id is known; others stay."""
    data = payload.get("data")
    for dataset in data if isinstance(data, list) else [data]:
        if isinstance(dataset, dict) and dataset.get("id") in names:
            dataset["name"] = names[dataset["id"]] or DEFAULT_DATASET_NAME[lang]
    return payload


async def prepare_dataset(
    state, lender: str | None, credential: str, workspace_id: str, dataset_id: str | None
) -> str:
    """Entering a workspace prepares its dataset (``list_documents`` binds it lazily); returns the opened id.

    With ``dataset_id`` only a visible dataset of the workspace opens; any other id is 404 ``NOT_FOUND``."""
    args = {
        "workspace_id": workspace_id,
        **({"dataset_id": dataset_id} if dataset_id else {}),
        "limit": 1,
    }
    try:
        corpus = await ends_session_on_401(
            state,
            lender,
            platform_json(state, "POST", "/am/v1/tools/list_documents", credential, args),
        )
    except MemoryError as exc:
        if dataset_id and exc.code is MemoryErrorCode.NOT_FOUND:
            raise MemoryError(
                code=MemoryErrorCode.NOT_FOUND, details={"object": "dataset"}
            ) from exc
        raise
    opened = corpus.get("dataset_id")
    if corpus.get("warnings") or not opened:
        codes = {w.get("code") for w in corpus.get("warnings", ())}
        known = {
            "RAGFLOW_UNCONFIGURED": "ragflow_not_configured",
            "DATASET_UNAVAILABLE": "ragflow_dataset_unavailable",
        }
        # The operator-facing reason travels in details; the UI shows only catalog text.
        reason = next((r for code, r in known.items() if code in codes), "dataset_prepare_failed")
        raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE, details={"reason": reason})
    return opened
