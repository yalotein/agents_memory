"""Account-private chats and saved searches: owner markers and request preparation."""

from __future__ import annotations

import hashlib
import json
import re

from fastapi import Request
from fastapi.responses import JSONResponse

from extensions.memory.errors import MemoryError, MemoryErrorCode, invalid_field

from .datasets import (
    dataset_document_ids,
    is_native,
    json_body,
    ragflow_auth,
    referenced_dataset_ids,
)
from .policy import ScopeResult, gateway_error
from .sessions import workspace_directory


def _chat_name_marker_from_owner_marker(marker: str) -> str:
    digest = marker.removeprefix("[agents-memory-owner:").removesuffix("]")
    return f"~am{digest[:16]}"


def _add_chat_owner(payload: dict, marker: str) -> dict:
    description = payload.get("description")
    description = description if isinstance(description, str) else ""
    if not description.startswith(marker):
        payload["description"] = f"{marker}\n{description}"
    name = payload.get("name")
    if isinstance(name, str):
        owner_suffix = _chat_name_marker_from_owner_marker(marker)
        # Dialog.name is varchar(255). Keep the original title intact when
        # there is room for the namespace suffix.
        if not name.endswith(owner_suffix) and len(name) + len(owner_suffix) <= 255:
            payload["name"] = f"{name}{owner_suffix}"
    return payload


def _strip_chat_owner(chat: dict, marker: str) -> None:
    description = chat.get("description")
    if isinstance(description, str) and description.startswith(marker):
        chat["description"] = description[len(marker):].lstrip("\n")
    name = chat.get("name")
    if isinstance(name, str):
        owner_suffix = _chat_name_marker_from_owner_marker(marker)
        if name.endswith(owner_suffix):
            chat["name"] = name[: -len(owner_suffix)]


def _is_chat_config_path(api_path: str) -> bool:
    return re.fullmatch(r"/chats/[^/]+", api_path) is not None


def _is_chat_path(api_path: str) -> bool:
    return (
        api_path == "/chats"
        or api_path.startswith("/chats/")
        or api_path == "/chat/completions"
        or re.fullmatch(r"/openai/[^/]+/chat/completions", api_path) is not None
    )


def chat_owner_marker(account_id: str) -> str:
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:24]
    return f"[agents-memory-owner:{digest}]"


def strip_chat_owner(payload: dict, marker: str) -> dict:
    data = payload.get("data") if isinstance(payload, dict) else None
    records = data.get("chats") if isinstance(data, dict) else None
    if isinstance(records, list):
        for record in records:
            if isinstance(record, dict):
                _strip_chat_owner(record, marker)
    elif isinstance(data, dict):
        _strip_chat_owner(data, marker)
    return payload


def _datasets_ok(dataset_ids, allowed: set[str] | None) -> bool:
    """``allowed=None`` (native mode): the tenant holds only this workspace's datasets."""
    return isinstance(dataset_ids, list) and (allowed is None or all(str(v) in allowed for v in dataset_ids))


async def accessible_dataset_ids(state, workspace_session: dict) -> set[str] | None:
    if is_native(workspace_session):
        return None
    directory = workspace_session.get("directory") or await workspace_directory(state, workspace_session["credential"])
    return {
        str(item["dataset_id"])
        for item in directory.get("workspaces", [])
        if isinstance(item, dict) and item.get("dataset_id")
    }


async def personal_chat_details(state, chat_id: str, marker: str, allowed_datasets: set[str] | None, auth=None):
    response = await state.client.get(f"{state.ragflow}/api/v1/chats/{chat_id}", headers=auth or ragflow_auth(state))
    if response.status_code != 200:
        return None
    payload = response.json()
    chat = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(chat, dict) or not str(chat.get("description", "")).startswith(marker):
        return None
    if not _datasets_ok(chat.get("dataset_ids") or [], allowed_datasets):
        return None
    return payload


async def personal_chat_list(state, request: Request, workspace_session: dict):
    marker = chat_owner_marker(workspace_session["account_id"])
    allowed_datasets = await accessible_dataset_ids(state, workspace_session)
    base_params = [
        (key, value)
        for key, value in request.query_params.multi_items()
        if key not in {"page", "page_size", "owner_ids"}
    ]
    all_chats = []
    page = 1
    while page <= 100:
        response = await state.client.get(
            f"{state.ragflow}/api/v1/chats",
            params=[*base_params, ("page", page), ("page_size", 100)],
            headers=ragflow_auth(state, workspace_session),
        )
        if response.status_code != 200:
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE)
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        chats = data.get("chats", []) if isinstance(data, dict) else []
        if not isinstance(chats, list) or not chats:
            break
        for chat in chats:
            if not isinstance(chat, dict) or not str(chat.get("description", "")).startswith(marker):
                continue
            if not _datasets_ok(chat.get("dataset_ids") or [], allowed_datasets):
                continue
            _strip_chat_owner(chat, marker)
            all_chats.append(chat)
        total = data.get("total", 0)
        if page * 100 >= total or len(chats) < 100:
            break
        page += 1
    try:
        page_number = max(1, int(request.query_params.get("page", "1")))
        page_size = min(100, max(1, int(request.query_params.get("page_size", "30"))))
    except ValueError:
        raise invalid_field("page", "int") from None
    start = (page_number - 1) * page_size
    result = {"code": 0, "data": {"chats": all_chats[start:start + page_size], "total": len(all_chats)}}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def workspace_owner_marker(kind: str, account_id: str) -> str:
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:24]
    return f"[agents-memory-{kind}-owner:{digest}]"


def search_scope_ids(search: dict) -> tuple[set[str], set[str]] | None:
    config = search.get("search_config") if isinstance(search, dict) else None
    kb_ids = config.get("kb_ids", []) if isinstance(config, dict) else []
    doc_ids = config.get("doc_ids", []) if isinstance(config, dict) else []
    if (
        not isinstance(kb_ids, list)
        or any(not isinstance(value, str) for value in kb_ids)
        or not isinstance(doc_ids, list)
        or any(not isinstance(value, str) for value in doc_ids)
    ):
        return None
    return set(kb_ids), set(doc_ids)


async def search_belongs_to_dataset(state, search: dict, dataset_id: str | None) -> bool:
    """``dataset_id=None`` (native mode): only the shape is checked; the tenant scopes the ids."""
    scope_ids = search_scope_ids(search)
    if scope_ids is None:
        return False
    if dataset_id is None:
        return True
    kb_ids, doc_ids = scope_ids
    if not kb_ids.issubset({dataset_id}):
        return False
    if doc_ids:
        owned_document_ids, _ = await dataset_document_ids(state, dataset_id)
        return doc_ids.issubset(owned_document_ids)
    return True


def strip_search_owner(payload: dict, marker: str) -> dict:
    data = payload.get("data") if isinstance(payload, dict) else None
    records = data.get("search_apps") if isinstance(data, dict) else None
    if isinstance(records, list):
        for record in records:
            if isinstance(record, dict):
                strip_search_owner_from_record(record, marker)
    elif isinstance(data, dict):
        strip_search_owner_from_record(data, marker)
    return payload


def strip_search_owner_from_record(search: dict, marker: str) -> None:
    description = search.get("description")
    if isinstance(description, str) and description.startswith(marker):
        search["description"] = description[len(marker):].lstrip("\n")


async def personal_search_details(state, search_id: str, marker: str, dataset_id: str | None, auth=None):
    response = await state.client.get(f"{state.ragflow}/api/v1/searches/{search_id}", headers=auth or ragflow_auth(state))
    if response.status_code != 200:
        return None
    payload = response.json()
    search = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(search, dict) or not str(search.get("description", "")).startswith(marker):
        return None
    if not await search_belongs_to_dataset(state, search, dataset_id):
        return None
    return payload


async def personal_search_list(state, request: Request, workspace_session: dict):
    marker = workspace_owner_marker("search", workspace_session["account_id"])
    page_size = request.query_params.get("page_size", "50")
    page_number = request.query_params.get("page", "1")
    try:
        page_size = max(1, min(100, int(page_size)))
        page_number = max(1, int(page_number))
    except (TypeError, ValueError):
        raise invalid_field("page", "int") from None
    dataset_id = None if is_native(workspace_session) else workspace_session["dataset_id"]
    searches = []
    upstream_page = 1
    while upstream_page <= 100:
        response = await state.client.get(
            f"{state.ragflow}/api/v1/searches",
            params={"page": upstream_page, "page_size": 100, "keywords": request.query_params.get("keywords", "")},
            headers=ragflow_auth(state, workspace_session),
        )
        if response.status_code != 200:
            raise MemoryError(code=MemoryErrorCode.RAGFLOW_UNAVAILABLE)
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        records = data.get("search_apps", []) if isinstance(data, dict) else []
        if not isinstance(records, list):
            break
        for record in records:
            if (
                isinstance(record, dict)
                and str(record.get("description", "")).startswith(marker)
                and await search_belongs_to_dataset(state, record, dataset_id)
            ):
                description = record.get("description", "")
                record["description"] = description[len(marker):].lstrip("\n")
                searches.append(record)
        total = data.get("total", 0) if isinstance(data, dict) else 0
        if upstream_page * 100 >= total or len(records) < 100:
            break
        upstream_page += 1
    start = (page_number - 1) * page_size
    return JSONResponse(
        {"code": 0, "data": {"search_apps": searches[start:start + page_size], "total": len(searches)}},
        headers={"Cache-Control": "no-store"},
    )


async def prepare_personal_search_request(state, path: str, request: Request, workspace_session: dict):
    """Restrict RAGFlow saved-search records to this account and selected dataset."""
    api_path = "/" + path.removeprefix("api/v1/")
    marker = workspace_owner_marker("search", workspace_session["account_id"])
    dataset_id = None if is_native(workspace_session) else workspace_session["dataset_id"]
    if api_path == "/searches" and request.method == "GET":
        return True, None, await personal_search_list(state, request, workspace_session)
    if api_path == "/searches" and request.method == "POST":
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            return False, None, None
        if not isinstance(body, dict):
            return False, None, None
        config = body.get("search_config", {})
        if not isinstance(config, dict) or not await search_belongs_to_dataset(state, {"search_config": config}, dataset_id):
            return False, None, None
        description = body.get("description") if isinstance(body.get("description"), str) else ""
        body["description"] = f"{marker}\n{description}"
        return True, json.dumps(body).encode("utf-8"), None

    match = re.fullmatch(r"/searches/([^/]+)(?:/(?:completion|completions))?", api_path)
    if not match:
        return False, None, None
    search_id = match.group(1)
    details = await personal_search_details(state, search_id, marker, dataset_id, ragflow_auth(state, workspace_session))
    if not details:
        return False, None, None
    if api_path.endswith(("/completion", "/completions")):
        return request.method == "POST", None, None
    if request.method == "GET":
        search = details.get("data") or {}
        description = search.get("description", "")
        search["description"] = description[len(marker):].lstrip("\n")
        return True, None, JSONResponse(details, headers={"Cache-Control": "no-store"})
    if request.method == "DELETE":
        return True, None, None
    if request.method == "PUT":
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            return False, None, None
        if not isinstance(body, dict):
            return False, None, None
        config = body.get("search_config")
        if not isinstance(config, dict) or not await search_belongs_to_dataset(state, {"search_config": config}, dataset_id):
            return False, None, None
        description = body.get("description") if isinstance(body.get("description"), str) else ""
        if not description.startswith(marker):
            body["description"] = f"{marker}\n{description}"
        return True, json.dumps(body).encode("utf-8"), None
    return False, None, None


async def prepare_personal_chat_request(state, path: str, request: Request, workspace_session: dict):
    """Virtualize RAGFlow's service-user chat list by agents-memory account."""
    api_path = "/" + path.removeprefix("api/v1/")
    if api_path == "/chats" and request.method == "GET":
        return True, None, await personal_chat_list(state, request, workspace_session)
    if api_path == "/chats" and request.method == "DELETE":
        return False, None, None

    marker = chat_owner_marker(workspace_session["account_id"])
    allowed_datasets = await accessible_dataset_ids(state, workspace_session)
    auth = ragflow_auth(state, workspace_session)
    chat_match = re.match(r"^/chats/([^/]+)(?:/|$)", api_path)
    if chat_match:
        details = await personal_chat_details(state, chat_match.group(1), marker, allowed_datasets, auth)
        if not details:
            return False, None, None
        # Session endpoints are nested under /chats/{id}, but their `name`
        # belongs to a conversation, not the assistant. Namespace only the
        # chat configuration itself and leave session payloads untouched.
        if not _is_chat_config_path(api_path):
            return True, None, None
        existing = details.get("data") or {}
        body = None
        if request.method in {"POST", "PUT", "PATCH"}:
            try:
                body = await request.json()
            except (ValueError, UnicodeDecodeError):
                return False, None, None
            if not isinstance(body, dict):
                return False, None, None
            if "dataset_ids" in body and not _datasets_ok(body.get("dataset_ids"), allowed_datasets):
                return False, None, None
            if "description" not in body and request.method == "PUT":
                body["description"] = existing.get("description", "")
            body = _add_chat_owner(body, marker)
            return True, json.dumps(body).encode("utf-8"), None
        return True, None, None

    if api_path == "/chats" and request.method == "POST":
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            return False, None, None
        if not isinstance(body, dict):
            return False, None, None
        if not _datasets_ok(body.get("dataset_ids", []), allowed_datasets):
            return False, None, None
        body = _add_chat_owner(body, marker)
        return True, json.dumps(body).encode("utf-8"), None

    completion_match = re.match(r"^/(?:openai/([^/]+)/chat/completions)$", api_path)
    if api_path == "/chat/completions" or completion_match:
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            return False, None, None
        chat_id = completion_match.group(1) if completion_match else body.get("chat_id") if isinstance(body, dict) else None
        if not isinstance(chat_id, str) or not chat_id:
            return False, None, None
        if not await personal_chat_details(state, chat_id, marker, allowed_datasets, auth):
            return False, None, None
        return True, None, None
    return False, None, None


async def _nested_ids_allowed(request: Request, allowed: set[str] | None) -> bool:
    """Every dataset id anywhere in a JSON body must be in ``allowed`` (``None``: native mode, no pin)."""
    if allowed is None or request.method not in {"POST", "PUT", "PATCH"}:
        return True
    return referenced_dataset_ids(await json_body(request)) <= allowed


def _personal_native(session: dict) -> bool:
    # One owner per personal tenant: the owner markers apply only in team sessions.
    return is_native(session) and session["workspace_kind"] != "team"


async def authorize_owned_chat(state, request: Request, session: dict, match: re.Match) -> ScopeResult:
    if _personal_native(session):
        return ScopeResult(True)
    if not await _nested_ids_allowed(request, await accessible_dataset_ids(state, session)):
        return ScopeResult(False)
    allowed, body, response = await prepare_personal_chat_request(state, "api/v1" + match.string, request, session)
    return ScopeResult(allowed, body=body, response=response)


async def authorize_owned_search(state, request: Request, session: dict, match: re.Match) -> ScopeResult:
    if _personal_native(session):
        return ScopeResult(True)
    if not await _nested_ids_allowed(request, None if is_native(session) else {session["dataset_id"]}):
        return ScopeResult(False)
    allowed, body, response = await prepare_personal_search_request(state, "api/v1" + match.string, request, session)
    return ScopeResult(allowed, body=body, response=response)


async def authorize_tenant(state, request: Request, session: dict, match: re.Match, route) -> ScopeResult:
    """Agents, Memories, Messages and Files: only on the workspace's own tenant (``route.mode == "native"``)."""
    if route.mode != "native":
        return ScopeResult(False, response=gateway_error(request, "ROUTE_NOT_ALLOWED"))
    if request.method == "POST" and match.string == "/messages":
        body = await json_body(request)
        if not isinstance(body, dict):
            raise invalid_field("body", "json_object")
        body["user_id"] = session["account_id"]  # a member writes memory messages only as themselves
        return ScopeResult(True, body=json.dumps(body).encode("utf-8"))
    return ScopeResult(True)
