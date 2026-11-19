"""Workspace dataset pinning and document-ownership checks."""

from __future__ import annotations

import re
import time

from fastapi import HTTPException, Request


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


def _workspace_retrieval_body(payload: dict, dataset_id: str) -> dict | None:
    dataset_ids = payload.get("dataset_ids")
    if dataset_ids is not None and (
        not isinstance(dataset_ids, list)
        or any(str(value) != dataset_id for value in dataset_ids)
    ):
        return None
    payload["dataset_ids"] = [dataset_id]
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
            raise HTTPException(status_code=502, detail="Could not verify document ownership")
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
    state.dataset_document_cache[dataset_id] = {
        "document_ids": document_ids,
        "image_ids": image_ids,
        "expires_at": time.time() + 60,
    }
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


async def scoped_dataset_request(state, path: str, method: str, dataset_id: str) -> bool:
    api_path = "/" + path.removeprefix("api/v1/")
    if api_path == "/datasets":
        return method == "GET"
    match = re.match(r"^/(?:datasets|chunks)/([^/]+)(?:/|$)", api_path)
    if match and match.group(1) == dataset_id:
        # A workspace member may manage dataset contents, but cannot
        # delete the workspace's dataset itself.
        return not (api_path == f"/datasets/{dataset_id}" and method == "DELETE")
    doc_match = re.match(r"^/documents/([^/]+)(?:/(preview))?$", api_path)
    if doc_match and method == "GET":
        document_ids, _ = await dataset_document_ids(state, dataset_id)
        return doc_match.group(1) in document_ids
    image_match = re.match(r"^/documents/images/([^/]+)$", api_path)
    if image_match and method == "GET":
        _, image_ids = await dataset_document_ids(state, dataset_id)
        return image_match.group(1) in image_ids
    return False
