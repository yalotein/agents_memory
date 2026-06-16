"""
标题: BackendVueStaticServing - 后端托管 Vue dist（可选，最终切换用）

Input:
  - Env:
      - RAGFLOW_SERVE_FRONTEND (optional, default="0"): "1" 启用后端托管前端
      - RAGFLOW_FRONTEND_DIST (optional): Vue build 输出目录；默认 `ragflow/knowledge/frontend-vue/dist`

Output:
  - side effects:
      - 在 Flask `app` 上注册路由：
          - 静态资源: GET /assets/<file>, GET /favicon.ico 等
          - SPA history fallback: 任何非 /v1/* /apidocs/* /flasgger_static/* 路径 -> dist/index.html

Why:
  - “完整框架迁移到 Vue”的最后一步是生产环境不再依赖 Next：
    - Vue build 成纯静态资源（dist）
    - 由后端（或反代）提供静态资源与 history fallback

References:
  - Flask `send_from_directory` - https://flask.palletsprojects.com/
  - Vue Router history mode - https://router.vuejs.org/guide/essentials/history-mode.html
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from flask import Flask, send_from_directory


def _is_enabled() -> bool:
    return str(os.environ.get("RAGFLOW_SERVE_FRONTEND", "0")).strip().lower() in ("1", "true", "yes", "on")


def _default_dist_dir() -> Path:
    # api/frontend.py -> ragflow/api/frontend.py ; repo root is ragflow/
    here = Path(__file__).resolve()
    repo_root = here.parents[1]  # ragflow/
    return (repo_root / "knowledge" / "frontend-vue" / "dist").resolve()


def _dist_dir() -> Path:
    raw = os.environ.get("RAGFLOW_FRONTEND_DIST", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return _default_dist_dir()


def _should_fallback_to_index(path: str, exclude_prefixes: Iterable[str]) -> bool:
    p = (path or "").lstrip("/")
    if not p:
        return True
    return not any(p.startswith(prefix.lstrip("/")) for prefix in exclude_prefixes)


def register_vue_frontend(app: Flask) -> None:
    """
    标题: register_vue_frontend - 给 Flask app 注册 Vue dist 静态托管与 SPA fallback

    Input:
      - app (Flask, required)

    Output:
      - side effects: 注册 routes

    Errors:
      - dist 不存在时返回 404 提示（不会影响 /v1 API）
    """
    if not _is_enabled():
        return

    dist = _dist_dir()
    exclude_prefixes = ("/v1/", "/api/", "/apidocs/", "/flasgger_static/")

    def send_index():
        index_path = dist / "index.html"
        if not index_path.exists():
            return (
                "Vue dist not found. Build it with `pnpm build` in `ragflow/knowledge/frontend-vue`, "
                "or disable backend serving by setting RAGFLOW_SERVE_FRONTEND=0.",
                404,
            )
        return send_from_directory(dist, "index.html")

    @app.get("/assets/<path:filename>")
    def vue_assets(filename: str):
        return send_from_directory(dist / "assets", filename)

    @app.get("/")
    def vue_root():
        return send_index()

    @app.get("/<path:subpath>")
    def vue_fallback(subpath: str):
        # Do not intercept API / docs paths
        if not _should_fallback_to_index(subpath, exclude_prefixes):
            return ("Not Found", 404)

        file_path = dist / subpath
        if file_path.exists() and file_path.is_file():
            return send_from_directory(dist, subpath)

        return send_index()






