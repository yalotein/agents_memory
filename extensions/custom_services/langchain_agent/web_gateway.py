"""Same-origin gateway for RAGFlow UI with agents-memory workspace scoping."""

from __future__ import annotations

import json
import hashlib
import asyncio
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.background import BackgroundTask

ROOT = Path(__file__).resolve().parents[3]
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
}
PLATFORM_PATHS = {
    "/tenant",
    "/keys",
    "/teams",
    "/provision-key",
    "/login",
    "/refresh",
    "/magic-link",
    "/health",
    "/ready",
}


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
        if not name.endswith(owner_suffix):
            # Dialog.name is varchar(255). Keep the original title intact when
            # there is room for the namespace suffix.
            if len(name) + len(owner_suffix) <= 255:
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


def _ragflow_language_code(language: str | None) -> str | None:
    if language == "zh":
        return "zh-Hans"
    if language == "en":
        return "en"
    return None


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


def _is_chat_config_path(api_path: str) -> bool:
    return re.fullmatch(r"/chats/[^/]+", api_path) is not None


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


def create_app() -> FastAPI:
    web = Path(os.environ.get("AM_RAGFLOW_WEB_DIST", ROOT / "ragflow/web/dist")).resolve()
    if not (web / "index.html").is_file():
        raise RuntimeError("Build the RAGFlow frontend before starting the Web gateway")
    platform = os.environ.get("AM_PLATFORM_URL", "http://127.0.0.1:18080").rstrip("/")
    ragflow = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
    ragflow_api_key = os.environ.get("RAGFLOW_API_KEY", "").strip()
    workspace_cookie = "am_workspace_session"
    language_cookie = "am_ui_language"
    workspace_session_ttl = 8 * 60 * 60
    workspace_directory_ttl = 3.0
    workspace_directory_cache_limit = 256

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(180, connect=5), follow_redirects=False
        ) as client:
            app.state.client = client
            # Opaque browser cookies resolve to server-side credentials. They
            # are intentionally process-local and expire on restart.
            app.state.workspace_sessions = {}
            app.state.dataset_document_cache = {}
            app.state.workspace_directory_cache = {}
            app.state.workspace_directory_lock = asyncio.Lock()
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(HTTPException)
    async def workspace_error_response(request: Request, exc: HTTPException):
        # RAGFlow's axios layer reads `message`; FastAPI's default `detail`
        # shape produces the confusing “Request error … undefined” toast.
        if request.url.path.startswith(("/api/", "/v1/")):
            return JSONResponse(
                {"code": exc.status_code, "message": str(exc.detail), "data": False},
                status_code=exc.status_code,
                headers=exc.headers,
            )
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.post("/workbench/language")
    async def set_workbench_language(request: Request):
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Expected a language") from exc
        language = body.get("language") if isinstance(body, dict) else None
        if language not in {"zh", "en"}:
            raise HTTPException(status_code=400, detail="Language must be 'zh' or 'en'")
        response = JSONResponse({"language": language}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            language_cookie,
            language,
            max_age=365 * 24 * 60 * 60,
            secure=(
                os.environ.get("AM_COOKIE_SECURE", "").lower() == "true"
                or (not os.environ.get("AM_COOKIE_SECURE") and request.url.scheme == "https")
                or request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip() == "https"
            ),
            samesite="lax",
            path="/",
        )
        return response

    async def call_memory_tool(name: str, api_key: str, arguments: dict):
        response = await app.state.client.post(
            f"{platform}/memory/tools/{name}",
            headers={"Authorization": f"Bearer {api_key}"},
            json=arguments,
        )
        if response.status_code == 429:
            raise HTTPException(status_code=429, detail="Workspace authorization is rate limited; retry shortly")
        if response.status_code >= 500:
            raise HTTPException(status_code=503, detail="Workspace authorization service is unavailable")
        if response.status_code == 401:
            raise HTTPException(status_code=401, detail="The agents-memory key is invalid or expired")
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail="Could not verify the selected workspace")
        payload = response.json()
        if payload.get("error"):
            raise HTTPException(status_code=403, detail="The selected workspace is not accessible")
        return payload

    async def accessible_workspace(api_key: str, workspace_id: str, *, force_refresh: bool = False):
        directory = await workspace_directory(api_key, force_refresh=force_refresh)
        return next(
            (item for item in directory.get("workspaces", []) if item.get("workspace_id") == workspace_id),
            None,
        )

    async def workspace_directory(api_key: str, *, force_refresh: bool = False):
        """Cache the membership directory briefly to coalesce UI request bursts.

        Every proxied RAGFlow call still verifies the selected workspace against
        agents-memory. The three-second bound limits stale membership after an
        external revoke; direct entry and explicit Workbench refresh bypass it.
        """
        cache = app.state.workspace_directory_cache
        cache_key = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
        now = time.monotonic()
        cached = cache.get(cache_key)
        if not force_refresh and cached and cached[0] > now:
            return cached[1]
        async with app.state.workspace_directory_lock:
            now = time.monotonic()
            cached = cache.get(cache_key)
            if not force_refresh and cached and cached[0] > now:
                return cached[1]
            directory = await call_memory_tool("list_accessible_workspaces", api_key, {})
            cache[cache_key] = (time.monotonic() + workspace_directory_ttl, directory)
            if len(cache) > workspace_directory_cache_limit:
                oldest_key = min(cache, key=lambda key: cache[key][0])
                cache.pop(oldest_key, None)
            return directory

    def invalidate_workspace_directory(api_key: str) -> None:
        cache_key = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
        app.state.workspace_directory_cache.pop(cache_key, None)

    async def account_id_for_key(api_key: str) -> str:
        response = await app.state.client.get(
            f"{platform}/tenant", headers={"Authorization": f"Bearer {api_key}"}
        )
        if response.status_code == 401:
            raise HTTPException(status_code=401, detail="The agents-memory key is invalid or expired")
        if response.status_code != 200:
            raise HTTPException(status_code=503, detail="Could not verify the agents-memory account")
        payload = response.json()
        account_id = payload.get("tenant_id") or payload.get("sub")
        if not isinstance(account_id, str) or not account_id:
            raise HTTPException(status_code=503, detail="The agents-memory account response is incomplete")
        return account_id

    async def session_from_cookie(request: Request):
        session_id = request.cookies.get(workspace_cookie, "")
        session = app.state.workspace_sessions.get(session_id)
        if not session or session["expires_at"] <= time.time():
            app.state.workspace_sessions.pop(session_id, None)
            return None
        return session

    @app.get("/workbench/session")
    async def current_session_directory(request: Request):
        session = await session_from_cookie(request)
        if not session:
            raise HTTPException(status_code=401, detail="No active workspace session")
        directory = await workspace_directory(session["api_key"], force_refresh=True)
        selected = next(
            (item for item in directory.get("workspaces", []) if item.get("workspace_id") == session["workspace_id"]),
            None,
        )
        if not selected or selected.get("dataset_id") != session["dataset_id"]:
            raise HTTPException(status_code=403, detail="Workspace membership or dataset binding changed")
        return JSONResponse(directory, headers={"Cache-Control": "no-store"})

    @app.post("/workbench/session")
    async def enter_workspace(request: Request):
        if not ragflow_api_key:
            raise HTTPException(status_code=503, detail="RAGFlow workspace access is not configured")
        authorization = request.headers.get("authorization", "")
        scheme, _, api_key = authorization.partition(" ")
        if scheme.lower() != "bearer" or not api_key.strip():
            prior_session = await session_from_cookie(request)
            api_key = prior_session["api_key"] if prior_session else ""
        if not api_key:
            raise HTTPException(status_code=401, detail="A personal agents-memory key is required")
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Expected a workspace_id") from exc
        workspace_id = body.get("workspace_id") if isinstance(body, dict) else None
        if not isinstance(workspace_id, str) or not workspace_id:
            raise HTTPException(status_code=400, detail="Expected a workspace_id")

        api_key = api_key.strip()
        workspace = await accessible_workspace(api_key, workspace_id, force_refresh=True)
        if not workspace:
            raise HTTPException(status_code=403, detail="The selected workspace is not accessible")
        account_id = await account_id_for_key(api_key)

        # This is an explicit enter action, so using the existing corpus tool
        # may lazily create the workspace's deterministic, server-bound dataset.
        corpus = await call_memory_tool(
            "corpus_documents", api_key, {"workspace_id": workspace_id, "page": 1, "page_size": 1}
        )
        dataset_id = corpus.get("dataset_id")
        if corpus.get("degraded") or not dataset_id:
            reason = corpus.get("reason", "")
            if "ragflow_not_configured" in reason:
                detail = "RAGFlow document service is not configured. Ask an administrator to connect it."
            elif "ragflow_dataset_unavailable" in reason:
                detail = (
                    "RAGFlow could not find or create this workspace's dataset. "
                    "No manual dataset registration is needed; an administrator should check "
                    "the server-side RAGFlow connection and service credential."
                )
            else:
                detail = "Could not prepare this workspace's RAGFlow dataset."
            raise HTTPException(status_code=503, detail=detail)

        # corpus_documents may have just created the workspace's first dataset.
        # The directory read above is cached for a few seconds, so invalidate it
        # before the first RAGFlow page request validates this new session.
        invalidate_workspace_directory(api_key)

        old_session_id = request.cookies.get(workspace_cookie, "")
        app.state.workspace_sessions.pop(old_session_id, None)
        session_id = secrets.token_urlsafe(32)
        app.state.workspace_sessions[session_id] = {
            "api_key": api_key,
            "workspace_id": workspace_id,
            "workspace_name": workspace.get("name") or workspace_id,
            "dataset_id": dataset_id,
            "account_id": account_id,
            "expires_at": time.time() + workspace_session_ttl,
        }
        response = JSONResponse({"redirect": f"/dataset/files/{dataset_id}"}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            workspace_cookie,
            session_id,
            max_age=workspace_session_ttl,
            httponly=True,
            secure=(
                os.environ.get("AM_COOKIE_SECURE", "").lower() == "true"
                or (not os.environ.get("AM_COOKIE_SECURE") and request.url.scheme == "https")
                or request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip() == "https"
            ),
            samesite="lax",
            path="/",
        )
        return response

    @app.delete("/workbench/session")
    async def leave_workspace(request: Request):
        session_id = request.cookies.get(workspace_cookie, "")
        app.state.workspace_sessions.pop(session_id, None)
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(workspace_cookie, path="/", httponly=True, samesite="lax")
        return response

    async def current_workspace_session(request: Request):
        session_id = request.cookies.get(workspace_cookie, "")
        session = app.state.workspace_sessions.get(session_id)
        if not session or session["expires_at"] <= time.time():
            app.state.workspace_sessions.pop(session_id, None)
            raise HTTPException(status_code=401, detail="Choose a workspace from agents-memory to continue")
        workspace = await accessible_workspace(session["api_key"], session["workspace_id"])
        if not workspace or workspace.get("dataset_id") != session["dataset_id"]:
            app.state.workspace_sessions.pop(session_id, None)
            raise HTTPException(status_code=403, detail="Workspace membership or dataset binding changed")
        return {
            **session,
            "workspace_name": workspace.get("name") or session["workspace_id"],
        }

    async def dataset_document_ids(dataset_id: str):
        cached = app.state.dataset_document_cache.get(dataset_id)
        if cached and cached["expires_at"] > time.time():
            return cached["document_ids"], cached["image_ids"]
        document_ids = set()
        image_ids = set()
        page = 1
        page_size = 100
        while page <= 100:
            response = await app.state.client.get(
                f"{ragflow}/api/v1/datasets/{dataset_id}/documents",
                params={"page": page, "page_size": page_size},
                headers={"Authorization": f"Bearer {ragflow_api_key}"},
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
        app.state.dataset_document_cache[dataset_id] = {
            "document_ids": document_ids,
            "image_ids": image_ids,
            "expires_at": time.time() + 60,
        }
        return document_ids, image_ids

    async def scoped_document_ingest(request: Request, dataset_id: str) -> bool:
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
        owned_document_ids, _ = await dataset_document_ids(dataset_id)
        return all(doc_id in owned_document_ids for doc_id in doc_ids)

    async def scoped_dataset_request(path: str, method: str, dataset_id: str) -> bool:
        api_path = "/" + path.removeprefix("api/v1/")
        if api_path == "/datasets":
            return method == "GET"
        match = re.match(r"^/(?:datasets|chunks)/([^/]+)(?:/|$)", api_path)
        if match and match.group(1) == dataset_id:
            # A workspace member may manage dataset contents, but cannot
            # delete the workspace's dataset itself.
            if api_path == f"/datasets/{dataset_id}" and method == "DELETE":
                return False
            return True
        doc_match = re.match(r"^/documents/([^/]+)(?:/(preview))?$", api_path)
        if doc_match and method == "GET":
            document_ids, _ = await dataset_document_ids(dataset_id)
            return doc_match.group(1) in document_ids
        image_match = re.match(r"^/documents/images/([^/]+)$", api_path)
        if image_match and method == "GET":
            _, image_ids = await dataset_document_ids(dataset_id)
            return image_match.group(1) in image_ids
        return False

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

    async def accessible_dataset_ids(workspace_session: dict) -> set[str]:
        directory = await workspace_directory(workspace_session["api_key"])
        return {
            str(item["dataset_id"])
            for item in directory.get("workspaces", [])
            if isinstance(item, dict) and item.get("dataset_id")
        }

    async def personal_chat_details(chat_id: str, marker: str, allowed_datasets: set[str]):
        response = await app.state.client.get(
            f"{ragflow}/api/v1/chats/{chat_id}",
            headers={"Authorization": f"Bearer {ragflow_api_key}"},
        )
        if response.status_code != 200:
            return None
        payload = response.json()
        chat = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(chat, dict) or not str(chat.get("description", "")).startswith(marker):
            return None
        dataset_ids = chat.get("dataset_ids") or []
        if not isinstance(dataset_ids, list) or any(str(value) not in allowed_datasets for value in dataset_ids):
            return None
        return payload

    async def personal_chat_list(request: Request, workspace_session: dict):
        marker = chat_owner_marker(workspace_session["account_id"])
        allowed_datasets = await accessible_dataset_ids(workspace_session)
        base_params = [
            (key, value)
            for key, value in request.query_params.multi_items()
            if key not in {"page", "page_size", "owner_ids"}
        ]
        all_chats = []
        page = 1
        while page <= 100:
            response = await app.state.client.get(
                f"{ragflow}/api/v1/chats",
                params=[*base_params, ("page", page), ("page_size", 100)],
                headers={"Authorization": f"Bearer {ragflow_api_key}"},
            )
            if response.status_code != 200:
                raise HTTPException(status_code=502, detail="Could not load personal chats")
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            chats = data.get("chats", []) if isinstance(data, dict) else []
            if not isinstance(chats, list) or not chats:
                break
            for chat in chats:
                if not isinstance(chat, dict) or not str(chat.get("description", "")).startswith(marker):
                    continue
                dataset_ids = chat.get("dataset_ids") or []
                if not isinstance(dataset_ids, list) or any(str(value) not in allowed_datasets for value in dataset_ids):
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
            raise HTTPException(status_code=400, detail="Invalid chat pagination") from None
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

    async def search_belongs_to_dataset(search: dict, dataset_id: str) -> bool:
        scope_ids = search_scope_ids(search)
        if scope_ids is None:
            return False
        kb_ids, doc_ids = scope_ids
        if not kb_ids.issubset({dataset_id}):
            return False
        if doc_ids:
            owned_document_ids, _ = await dataset_document_ids(dataset_id)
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

    async def personal_search_details(search_id: str, marker: str, dataset_id: str):
        response = await app.state.client.get(
            f"{ragflow}/api/v1/searches/{search_id}",
            headers={"Authorization": f"Bearer {ragflow_api_key}"},
        )
        if response.status_code != 200:
            return None
        payload = response.json()
        search = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(search, dict) or not str(search.get("description", "")).startswith(marker):
            return None
        if not await search_belongs_to_dataset(search, dataset_id):
            return None
        return payload

    async def personal_search_list(request: Request, workspace_session: dict):
        marker = workspace_owner_marker("search", workspace_session["account_id"])
        page_size = request.query_params.get("page_size", "50")
        page_number = request.query_params.get("page", "1")
        try:
            page_size = max(1, min(100, int(page_size)))
            page_number = max(1, int(page_number))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid search pagination") from None
        searches = []
        upstream_page = 1
        while upstream_page <= 100:
            response = await app.state.client.get(
                f"{ragflow}/api/v1/searches",
                params={"page": upstream_page, "page_size": 100, "keywords": request.query_params.get("keywords", "")},
                headers={"Authorization": f"Bearer {ragflow_api_key}"},
            )
            if response.status_code != 200:
                raise HTTPException(status_code=502, detail="Could not load workspace searches")
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            records = data.get("search_apps", []) if isinstance(data, dict) else []
            if not isinstance(records, list):
                break
            for record in records:
                if (
                    isinstance(record, dict)
                    and str(record.get("description", "")).startswith(marker)
                    and await search_belongs_to_dataset(record, workspace_session["dataset_id"])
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

    async def prepare_personal_search_request(path: str, request: Request, workspace_session: dict):
        """Restrict RAGFlow saved-search records to this account and selected dataset."""
        api_path = "/" + path.removeprefix("api/v1/")
        marker = workspace_owner_marker("search", workspace_session["account_id"])
        dataset_id = workspace_session["dataset_id"]
        if api_path == "/searches" and request.method == "GET":
            return True, None, await personal_search_list(request, workspace_session)
        if api_path == "/searches" and request.method == "POST":
            try:
                body = await request.json()
            except (ValueError, UnicodeDecodeError):
                return False, None, None
            if not isinstance(body, dict):
                return False, None, None
            config = body.get("search_config", {})
            if not isinstance(config, dict) or not await search_belongs_to_dataset({"search_config": config}, dataset_id):
                return False, None, None
            description = body.get("description") if isinstance(body.get("description"), str) else ""
            body["description"] = f"{marker}\n{description}"
            return True, json.dumps(body).encode("utf-8"), None

        match = re.fullmatch(r"/searches/([^/]+)(?:/(?:completion|completions))?", api_path)
        if not match:
            return False, None, None
        search_id = match.group(1)
        details = await personal_search_details(search_id, marker, dataset_id)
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
            if not isinstance(config, dict) or not await search_belongs_to_dataset({"search_config": config}, dataset_id):
                return False, None, None
            description = body.get("description") if isinstance(body.get("description"), str) else ""
            if not description.startswith(marker):
                body["description"] = f"{marker}\n{description}"
            return True, json.dumps(body).encode("utf-8"), None
        return False, None, None

    async def prepare_personal_chat_request(path: str, request: Request, workspace_session: dict):
        """Virtualize RAGFlow's service-user chat list by agents-memory account."""
        api_path = "/" + path.removeprefix("api/v1/")
        if api_path == "/chats" and request.method == "GET":
            return True, None, await personal_chat_list(request, workspace_session)
        if api_path == "/chats" and request.method == "DELETE":
            return False, None, None

        marker = chat_owner_marker(workspace_session["account_id"])
        allowed_datasets = await accessible_dataset_ids(workspace_session)
        chat_match = re.match(r"^/chats/([^/]+)(?:/|$)", api_path)
        if chat_match:
            details = await personal_chat_details(chat_match.group(1), marker, allowed_datasets)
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
                if "dataset_ids" in body:
                    datasets = body.get("dataset_ids")
                    if not isinstance(datasets, list) or any(str(value) not in allowed_datasets for value in datasets):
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
            datasets = body.get("dataset_ids", [])
            if not isinstance(datasets, list) or any(str(value) not in allowed_datasets for value in datasets):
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
            if not await personal_chat_details(chat_id, marker, allowed_datasets):
                return False, None, None
            return True, None, None
        return False, None, None

    @app.api_route(
        "/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )
    async def route(path: str, request: Request):
        url_path = "/" + path
        is_platform = (
            (
                url_path in PLATFORM_PATHS
                and (
                    url_path not in {"/login", "/refresh", "/magic-link"}
                    or request.method == "POST"
                )
            )
            or url_path.startswith(("/workbench", "/memory/", "/teams/", "/keys/", "/invites/", "/a2a/"))
            or (url_path == "/agent" and request.method == "POST")
        )
        is_ragflow = url_path.startswith(("/api/", "/v1/"))
        chat_body = None
        search_body = None
        retrieval_body = None
        metadata_dataset_query = None
        if is_ragflow and not request.cookies.get(workspace_cookie):
            raise HTTPException(status_code=401, detail="Choose a workspace in agents-memory before using RAGFlow")
        if is_platform or is_ragflow:
            base = platform if is_platform else ragflow
            url = base + url_path
            headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
            # Team administration is performed with the member's agents-memory
            # identity. After a full-page trip through RAGFlow, the browser's
            # in-memory key is gone; recover it only from the HttpOnly server
            # session and leave the platform's existing owner/member checks in
            # charge of each operation.
            if is_platform and url_path.startswith(("/teams", "/invites/", "/memory/")):
                identity_session = await session_from_cookie(request)
                if identity_session:
                    headers["authorization"] = f"Bearer {identity_session['api_key']}"
            if is_ragflow and request.cookies.get(workspace_cookie):
                workspace_session = await current_workspace_session(request)
                api_path = "/" + path.removeprefix("api/v1/")
                is_chat_path = (
                    api_path == "/chats"
                    or api_path.startswith("/chats/")
                    or api_path == "/chat/completions"
                    or re.fullmatch(r"/openai/[^/]+/chat/completions", api_path) is not None
                )
                if is_chat_path:
                    chat_allowed, chat_body, chat_response = await prepare_personal_chat_request(
                        path, request, workspace_session
                    )
                    if chat_response is not None:
                        return chat_response
                else:
                    chat_allowed = False
                retrieval_path = api_path in {"/datasets/search", "/retrieval"}
                if request.method == "POST" and retrieval_path:
                    try:
                        body = await request.json()
                    except (ValueError, UnicodeDecodeError):
                        raise HTTPException(status_code=400, detail="Expected a retrieval request") from None
                    if not isinstance(body, dict):
                        raise HTTPException(status_code=400, detail="Expected a retrieval request")
                    retrieval_body = _workspace_retrieval_body(body, workspace_session["dataset_id"])
                    if retrieval_body is None:
                        raise HTTPException(status_code=403, detail="Retrieval is outside the selected workspace")
                is_search_path = api_path == "/searches" or api_path.startswith("/searches/")
                if is_search_path:
                    search_allowed, search_body, search_response = await prepare_personal_search_request(
                        path, request, workspace_session
                    )
                    if search_response is not None:
                        return search_response
                else:
                    search_allowed = False
                if request.method == "POST" and api_path == "/auth/logout":
                    session_id = request.cookies.get(workspace_cookie, "")
                    app.state.workspace_sessions.pop(session_id, None)
                    response = JSONResponse({"code": 0, "data": True}, headers={"Cache-Control": "no-store"})
                    response.delete_cookie(workspace_cookie, path="/", httponly=True, samesite="lax")
                    return response
                scoped_request = await scoped_dataset_request(
                    path, request.method, workspace_session["dataset_id"]
                )
                scoped_request = scoped_request or retrieval_body is not None
                metadata_dataset_path = api_path in {
                    "/datasets/metadata/flattened",
                    "/datasets/tags/aggregation",
                }
                if request.method == "GET" and metadata_dataset_path:
                    metadata_dataset_query = _workspace_dataset_ids_query(
                        request.query_params, workspace_session["dataset_id"]
                    )
                    if metadata_dataset_query is None:
                        raise HTTPException(status_code=403, detail="Dataset metadata is outside the selected workspace")
                    scoped_request = True
                scoped_request = scoped_request or chat_allowed
                scoped_request = scoped_request or search_allowed
                if request.method == "POST" and api_path == "/documents/ingest":
                    scoped_request = await scoped_document_ingest(
                        request, workspace_session["dataset_id"]
                    )
                # Agents-memory is the entry point, not a replacement RAGFlow
                # feature allowlist. Once membership and the workspace session
                # are valid, pass native RAGFlow operations through by default.
                # Keep explicit authorization only where the product has a
                # confirmed private/shared boundary: workspace datasets,
                # account-private chats, and account-private saved searches.
                dataset_resource_path = (
                    api_path == "/datasets"
                    or api_path.startswith(("/datasets/", "/chunks/", "/documents/"))
                ) and api_path != "/documents/upload"
                if (
                    (dataset_resource_path and not scoped_request)
                    or (is_chat_path and not chat_allowed)
                    or (is_search_path and not search_allowed)
                ):
                    raise HTTPException(status_code=403, detail="This RAGFlow operation is outside the selected workspace")
                headers["authorization"] = f"Bearer {ragflow_api_key}"
                headers.pop("cookie", None)
                if path == "api/v1/datasets":
                    query = _workspace_dataset_query_params(
                        request.query_params, workspace_session["dataset_id"]
                    )
                    url += "?" + urlencode(query)
                elif metadata_dataset_query is not None:
                    url += "?" + urlencode(metadata_dataset_query)
                elif request.url.query:
                    url += "?" + request.url.query
                document_list_match = re.match(
                    r"^api/v1/datasets/([^/]+)/documents$", path
                )
                if document_list_match and request.method in {"POST", "DELETE"}:
                    app.state.dataset_document_cache.pop(document_list_match.group(1), None)
            elif request.url.query:
                url += "?" + request.url.query
            # Raw streaming responses are forwarded without decompression.
            headers["accept-encoding"] = "identity"
            if is_ragflow and request.cookies.get(workspace_cookie) and (chat_body is not None or search_body is not None or retrieval_body is not None):
                headers.pop("content-length", None)
                headers.pop("content-encoding", None)
                headers["content-type"] = "application/json"
            outgoing = app.state.client.build_request(
                request.method,
                url,
                headers=headers,
                content=(
                    chat_body if chat_body is not None else
                    search_body if search_body is not None else
                    json.dumps(retrieval_body).encode("utf-8") if retrieval_body is not None else
                    request.stream()
                ),
            )
            try:
                upstream = await app.state.client.send(outgoing, stream=True)
            except httpx.RequestError as exc:
                raise HTTPException(status_code=502, detail="Backend unavailable") from exc
            if (
                is_platform
                and url_path.startswith(("/teams", "/invites/"))
                and request.method != "GET"
                and upstream.status_code < 400
            ):
                identity_session = await session_from_cookie(request)
                if identity_session:
                    invalidate_workspace_directory(identity_session["api_key"])
            response_headers = {
                k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS
            }
            if is_ragflow and request.cookies.get(workspace_cookie):
                response_headers.pop("set-cookie", None)
                api_path = "/" + path.removeprefix("api/v1/")
                if is_chat_path and upstream.status_code == 200 and api_path not in {"/chat/completions"} and not api_path.endswith("/chat/completions"):
                    try:
                        payload = json.loads(await upstream.aread())
                    except (ValueError, UnicodeDecodeError):
                        payload = None
                    if isinstance(payload, dict):
                        strip_chat_owner(payload, chat_owner_marker(workspace_session["account_id"]))
                        await upstream.aclose()
                        return JSONResponse(payload, status_code=upstream.status_code, headers={
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                        })
                if is_search_path and upstream.status_code == 200 and request.method in {"GET", "PUT"}:
                    try:
                        payload = json.loads(await upstream.aread())
                    except (ValueError, UnicodeDecodeError):
                        payload = None
                    if isinstance(payload, dict):
                        strip_search_owner(payload, workspace_owner_marker("search", workspace_session["account_id"]))
                        await upstream.aclose()
                        return JSONResponse(payload, status_code=upstream.status_code, headers={
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                        })
                if api_path == "/users/me" and request.method == "GET":
                    try:
                        payload = json.loads(await upstream.aread())
                    except (ValueError, UnicodeDecodeError):
                        await upstream.aclose()
                        raise HTTPException(status_code=502, detail="Invalid RAGFlow profile response")
                    data = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(data, dict):
                        data.update(
                            {
                                "id": workspace_session["workspace_id"],
                                "nickname": workspace_session["workspace_name"],
                                "email": "",
                                "access_token": "",
                                "password": "",
                                "is_superuser": False,
                                "language": _ragflow_language_code(request.cookies.get(language_cookie))
                                or data.get("language"),
                            }
                        )
                    await upstream.aclose()
                    return JSONResponse(payload, status_code=upstream.status_code, headers={
                        "Cache-Control": "no-store",
                        "X-Content-Type-Options": "nosniff",
                    })
                dataset_detail = re.fullmatch(
                    rf"/datasets/{re.escape(workspace_session['dataset_id'])}", api_path
                )
                if request.method == "GET" and (api_path == "/datasets" or dataset_detail):
                    try:
                        payload = json.loads(await upstream.aread())
                    except (ValueError, UnicodeDecodeError):
                        payload = None
                    if isinstance(payload, dict):
                        data = payload.get("data")
                        datasets = data if isinstance(data, list) else [data]
                        for dataset in datasets:
                            if isinstance(dataset, dict) and dataset.get("id") == workspace_session["dataset_id"]:
                                dataset["name"] = workspace_session["workspace_name"]
                        await upstream.aclose()
                        return JSONResponse(payload, status_code=upstream.status_code, headers={
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                        })
            response = StreamingResponse(
                upstream.aiter_raw(),
                status_code=upstream.status_code,
                headers=response_headers,
                background=BackgroundTask(upstream.aclose),
            )
            # Preserve repeated cookies rather than folding them into one header.
            cookies = upstream.headers.get_list("set-cookie")
            if cookies and not (is_ragflow and request.cookies.get(workspace_cookie)):
                del response.headers["set-cookie"]
                for cookie in cookies:
                    response.headers.append("set-cookie", cookie)
            return response

        if request.method not in {"GET", "HEAD"}:
            raise HTTPException(status_code=405)
        if path in {"login", "login-next"}:
            return RedirectResponse("/workbench", status_code=307, headers={"Cache-Control": "no-store"})
        if (
            not request.cookies.get(workspace_cookie)
            and (not path or not Path(path).suffix)
            and path != "workbench"
            and not path.startswith("workbench/")
        ):
            return RedirectResponse("/workbench", status_code=307, headers={"Cache-Control": "no-store"})
        if path == "conf.json":
            config_path = web / "conf.json"
            if config_path.is_file():
                try:
                    config = json.loads(config_path.read_text())
                except (OSError, json.JSONDecodeError):
                    config = {}
                if isinstance(config, dict):
                    config.setdefault("workbenchUrl", "/workbench")
                    return JSONResponse(config, headers={"Cache-Control": "no-store"})
        target = (web / path).resolve()
        if not target.is_relative_to(web):
            raise HTTPException(status_code=404)
        if target.is_file():
            return FileResponse(target)
        if path and Path(path).suffix:
            raise HTTPException(status_code=404)
        index_html = (web / "index.html").read_text()
        language = _ragflow_language_code(request.cookies.get(language_cookie))
        if language:
            bootstrap = f'<script>localStorage.setItem("lng", "{language}")</script>'
            index_html = index_html.replace("</head>", f"{bootstrap}</head>", 1)
        return HTMLResponse(index_html, headers={"Cache-Control": "no-store"})

    return app
