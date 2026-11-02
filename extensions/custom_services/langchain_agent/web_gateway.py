"""Private same-origin gateway for built RAGFlow UI and the platform workbench.

This proxy never inserts operator credentials: the browser's authentication is
forwarded unchanged to its appropriate backend. Mounting both UIs is not proof
of cross-plane identity/ACL parity; that requires separate acceptance gates.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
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


def create_app() -> FastAPI:
    web = Path(os.environ.get("AM_RAGFLOW_WEB_DIST", ROOT / "ragflow/web/dist")).resolve()
    if not (web / "index.html").is_file():
        raise RuntimeError("Build the RAGFlow frontend before starting the Web gateway")
    platform = os.environ.get("AM_PLATFORM_URL", "http://127.0.0.1:18080").rstrip("/")
    ragflow = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(180, connect=5), follow_redirects=False
        ) as client:
            app.state.client = client
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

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
        if is_platform or is_ragflow:
            base = platform if is_platform else ragflow
            url = base + url_path
            if request.url.query:
                url += "?" + request.url.query
            headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
            # Raw streaming responses are forwarded without decompression.
            headers["accept-encoding"] = "identity"
            outgoing = app.state.client.build_request(
                request.method, url, headers=headers, content=request.stream()
            )
            try:
                upstream = await app.state.client.send(outgoing, stream=True)
            except httpx.RequestError as exc:
                raise HTTPException(status_code=502, detail="Backend unavailable") from exc
            response_headers = {
                k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS
            }
            response = StreamingResponse(
                upstream.aiter_raw(),
                status_code=upstream.status_code,
                headers=response_headers,
                background=BackgroundTask(upstream.aclose),
            )
            # Preserve repeated cookies rather than folding them into one header.
            cookies = upstream.headers.get_list("set-cookie")
            if cookies:
                del response.headers["set-cookie"]
                for cookie in cookies:
                    response.headers.append("set-cookie", cookie)
            return response

        if request.method not in {"GET", "HEAD"}:
            raise HTTPException(status_code=405)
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
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})

    return app
