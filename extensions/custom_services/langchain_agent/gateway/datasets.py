"""Workspace dataset pinning and document-ownership checks."""

from __future__ import annotations

import json
import re
import time

from fastapi import Request

from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .policy import RETRIEVAL_PIN_FIELDS, ScopeResult, gateway_error

DATASET_ID_KEYS = frozenset({"kb_ids", "dataset_ids", "kb_id", "dataset_id"})
DOCUMENT_CACHE_LIMIT = 256


def is_native(session: dict) -> bool:
    """The request runs on the workspace's own RAGFlow tenant (``tenant_tokens.WorkspaceRoute``)."""
    route = session.get("route")
    return route is not None and route.mode == "native"


def ragflow_auth(state, session: dict | None = None) -> dict[str, str]:
    """The upstream bearer: the workspace token in native mode, the service key otherwise."""
    token = session["route"].token if session is not None and is_native(session) else state.ragflow_api_key
    return {"Authorization": f"Bearer {token}"}


def _workspace_dataset_query_params(query_params, dataset_id: str) -> dict[str, str]:
    query = dict(query_params)
    # Native RAGFlow screens use both `id` and `ids` to resolve dataset names.
    # Preserve the requested filter shape while pinning it to the selected
    # workspace; sending both makes RAGFlow reject the request with code 102.
    if "ids" in query:
        query.pop("id", None)
        query["ids"] = dataset_id
    else:
        query.pop("ids", None)
        query["id"] = dataset_id
    return query


def _workspace_retrieval_body(payload: dict, dataset_id: str, field: str = "dataset_ids") -> dict | None:
    dataset_ids = payload.get(field)
    if dataset_ids is not None and (
        not isinstance(dataset_ids, list)
        or any(str(value) != dataset_id for value in dataset_ids)
    ):
        return None
    payload[field] = [dataset_id]
    return payload


def _workspace_dataset_ids_query(query_params, dataset_id: str) -> dict[str, str] | None:
    query = dict(query_params)
    requested = query.get("dataset_ids")
    if requested and any(value != dataset_id for value in requested.split(",") if value):
        return None
    query["dataset_ids"] = dataset_id
    return query


async def dataset_document_ids(state, dataset_id: str):
    cached = state.dataset_document_cache.get(dataset_id)
    if cached and cached["expires_at"] > time.time():
        return cached["document_ids"], cached["image_ids"]
    document_ids = set()
    image_ids = set()
    page = 1
    page_size = 100
    while page <= 100:
        response = await state.client.get(
            f"{state.ragflow}/api/v1/datasets/{dataset_id}/documents",
            params={"page": page, "page_size": page_size},
            headers={"Authorization": f"Bearer {state.ragflow_api_key}"},
        )
        if response.status_code != 200:
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE)
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        docs = data.get("docs", []) if isinstance(data, dict) else []
        if not isinstance(docs, list) or not docs:
            break
        for document in docs:
            if not isinstance(document, dict):
                continue
            if document.get("id"):
                document_ids.add(str(document["id"]))
            thumbnail = document.get("thumbnail")
            if isinstance(thumbnail, str) and "/documents/images/" in thumbnail:
                image_ids.add(thumbnail.split("/documents/images/", 1)[1].split("?", 1)[0])
        total = data.get("total", 0)
        if len(document_ids) >= total or len(docs) < page_size:
            break
        page += 1
    cache = state.dataset_document_cache
    cache[dataset_id] = {
        "document_ids": document_ids,
        "image_ids": image_ids,
        "expires_at": time.time() + 60,
    }
    while len(cache) > DOCUMENT_CACHE_LIMIT:
        del cache[min(cache, key=lambda key: cache[key]["expires_at"])]
    return document_ids, image_ids


async def scoped_document_ingest(state, request: Request, dataset_id: str) -> bool:
    """Authorize RAGFlow's global ingest endpoint by selected-dataset ownership."""
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return False
    doc_ids = payload.get("doc_ids") if isinstance(payload, dict) else None
    if (
        not isinstance(doc_ids, list)
        or not doc_ids
        or any(not isinstance(doc_id, str) or not doc_id for doc_id in doc_ids)
    ):
        return False
    owned_document_ids, _ = await dataset_document_ids(state, dataset_id)
    return all(doc_id in owned_document_ids for doc_id in doc_ids)


def referenced_dataset_ids(body: object) -> set[str]:
    """String values of `kb_ids`, `dataset_ids`, `kb_id` and `dataset_id` at any depth."""
    found: set[str] = set()
    stack = [body]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key in DATASET_ID_KEYS:
                    for item in value if isinstance(value, list) else [value]:
                        if isinstance(item, str):
                            found.update([item] if item else [])
                        elif item is not None:
                            found.add(f"<non-string {key}>")  # fails any subset check closed
                stack.append(value)
    return found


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
    dataset_id = session["dataset_id"]
    api_path = match.string
    native = is_native(session)  # the tenant holds only this workspace's datasets: no dataset pins
    if native and "dataset_id" not in match.groupdict():
        return ScopeResult(True)
    if api_path == "/datasets":
        query = {k: v for k, v in request.query_params.items() if not k.endswith("[]")}
        return ScopeResult(True, query=_workspace_dataset_query_params(query, dataset_id))
    if api_path in {"/datasets/tags/aggregation", "/datasets/metadata/flattened"}:
        requested = ",".join(_query_values(request, "dataset_ids"))
        query = {k: v for k, v in request.query_params.items() if not k.endswith("[]")}
        query = _workspace_dataset_ids_query({**query, "dataset_ids": requested}, dataset_id)
        return ScopeResult(query is not None, query=query)
    if not native and match.group("dataset_id") != dataset_id:
        return ScopeResult(False)
    dataset_id = match.group("dataset_id")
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


async def authorize_owned_doc(state, request: Request, session: dict, match: re.Match) -> ScopeResult:
    if is_native(session):  # RAGFlow tenant-checks document, image and thumbnail ids (P10-1)
        return ScopeResult(True)
    dataset_id = session["dataset_id"]
    api_path = match.string
    if api_path == "/documents/ingest":
        return ScopeResult(await scoped_document_ingest(state, request, dataset_id))
    document_ids, image_ids = await dataset_document_ids(state, dataset_id)
    if api_path == "/thumbnails":
        requested = set(_query_values(request, "doc_ids"))
        return ScopeResult(bool(requested) and requested <= document_ids)
    if "image_id" in match.groupdict():
        return ScopeResult(match.group("image_id") in image_ids)
    return ScopeResult(match.group("doc_id") in document_ids)


async def authorize_retrieval(state, request: Request, session: dict, match: re.Match) -> ScopeResult:
    from .ownership import (  # local: ownership imports this module
        accessible_dataset_ids,
        chat_owner_marker,
        personal_chat_details,
        personal_search_details,
        workspace_owner_marker,
    )

    native = is_native(session)
    if native and session["workspace_kind"] != "team":  # a personal tenant has one owner: nothing to check
        return ScopeResult(True)
    dataset_id = None if native else session["dataset_id"]
    if not native and match.groupdict().get("dataset_id", dataset_id) != dataset_id:
        return ScopeResult(False)
    body = await json_body(request)
    if not isinstance(body, dict):
        raise invalid_field("body", "retrieval_request")
    if not native and not referenced_dataset_ids(body) <= {dataset_id}:
        return ScopeResult(False)
    auth = ragflow_auth(state, session)
    search_id = body.get("search_id")
    if search_id and not (isinstance(search_id, str) and await personal_search_details(
        state, search_id, workspace_owner_marker("search", session["account_id"]), dataset_id, auth
    )):
        return ScopeResult(False)
    chat_id = body.get("chat_id")
    if chat_id and not (isinstance(chat_id, str) and await personal_chat_details(
        state, chat_id, chat_owner_marker(session["account_id"]), await accessible_dataset_ids(state, session), auth
    )):
        return ScopeResult(False)
    if native:  # team members share the tenant; only the account-private chat and search ids are checked
        return ScopeResult(True)
    field = RETRIEVAL_PIN_FIELDS.get(match.string)
    if field and _workspace_retrieval_body(body, dataset_id, field) is None:
        return ScopeResult(False)
    return ScopeResult(True, body=json.dumps(body).encode("utf-8"))
