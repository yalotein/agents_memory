"""Shared state and helpers of the tenant migration (split from ragflow_migrate.py).

The context, plan and item records, the RAGFlow list and copy helpers, and the
``ragflow_migration_items`` progress rows the migrate, rollback and chats steps share.
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa

from . import db
from ._dsn import maint_dsn
from .move_projections import _event_stem

_ITEMS = "agents_memory.ragflow_migration_items"
_DONE = ("copied", "skipped", "deleted")
_PAGE = 100  # RAGFlow's REST_API_MAX_PAGE_SIZE
# Native objects a rollback never deletes: (kind, list path, list key, name field).
_STRANDED = (
    ("agent", "/agents", "canvas", "title"),
    ("memory", "/memories", "memory_list", "name"),
    ("file", "/files", "files", "name"),
    ("chat", "/chats", "chats", "name"),
    ("search", "/searches", "search_apps", "name"),
    ("dataset", "/datasets", None, "name"),
)


def _engine() -> sa.Engine:
    """The maintenance (am_maint) engine for the migration commands: they walk every scope."""
    return db.create_engine(maint_dsn())


@dataclass
class MigrateCtx:
    store: Any  # MemoryRepo: bindings, items, annotations, scope_lock
    index: Any  # the service-key RagflowIndex
    tenants: Any  # RagflowTenants
    sleep: Callable[[float], None] = time.sleep
    parse_timeout_s: float = 600.0


@dataclass
class MigrationPlan:
    scope_id: str
    legacy_dataset_id: str
    documents: int
    bytes: int
    projections_skipped: int
    chats: int
    searches: int


class _Refused(Exception):
    """A compare-and-set lost: roll the transaction back and report."""


# -- RAGFlow helpers ---------------------------------------------------------------------------


def _ok(resp: Any, what: str) -> Any:
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != 0:
        raise RuntimeError(f"RAGFlow {what}: code {body.get('code')}")
    return body.get("data")


def _list(view: Any, path: str, key: str | None, **params: Any) -> list[dict]:
    """Every row of a paged RAGFlow list (``data`` is the list, or ``data[key]``); raises on error."""
    rows: list[dict] = []
    for page in range(1, 1001):
        data = _ok(
            view._client.get(path, params={**params, "page": page, "page_size": _PAGE}),
            f"GET {path}",
        )
        batch = (data if key is None else (data or {}).get(key)) or []
        rows.extend(batch)
        if len(batch) < _PAGE:
            return rows
    raise RuntimeError(f"RAGFlow GET {path}: pagination guard tripped")


def _is_projection(doc: dict) -> bool:
    """A memory projection: the name and the projection writer's meta_fields agree (a user file can
    only match by name).
    """
    stem = _event_stem(doc.get("name", ""))
    return stem is not None and (doc.get("meta_fields") or {}).get("event_id") == stem


def _docs(view: Any, dataset_id: str) -> list[dict]:
    return _list(view, f"/datasets/{dataset_id}/documents", "docs")


def _dataset(view: Any, dataset_id: str) -> dict:
    rows = _ok(view._client.get("/datasets", params={"id": dataset_id}), "GET /datasets") or []
    if not rows:
        raise LookupError("legacy dataset not found in RAGFlow")
    return rows[0]


def _legacy_refs(svc: Any, legacy: str) -> tuple[list[dict], list[dict]]:
    """Service-tenant chats and searches that read the legacy dataset (P10-10 migrates them)."""
    chats = [c for c in _list(svc, "/chats", "chats") if legacy in (c.get("dataset_ids") or [])]
    searches = []
    for s in _list(svc, "/searches", "search_apps"):
        detail = _ok(svc._client.get(f"/searches/{s['id']}"), "GET /searches/<id>") or {}
        if legacy in ((detail.get("search_config") or {}).get("kb_ids") or []):
            searches.append(detail)
    return chats, searches


def _tenant_view(ctx: MigrateCtx, scope_id: str) -> Any:
    token = ctx.tenants.token_for(scope_id, states=frozenset({"ready", "migrating", "active"}))
    if token is None:
        raise LookupError("the workspace tenant has no token")
    view = copy.copy(ctx.index)
    view._client, view._mode = ctx.index._client_for_token(token), "tenant"
    return view


def _copy_one(
    src_view: Any,
    src_ds: str,
    doc: dict,
    dst_view: Any,
    dst_ds: str,
    timeout_s: float,
    on_upload: Callable[[str], None],
) -> tuple[str | None, bool]:
    """Download, upload, copy meta/parser config/enabled, parse. Returns (target id, parsed DONE)."""
    blob = src_view.download_document(src_ds, doc["id"])
    if blob is None:
        return None, False
    up = dst_view.upload_document(dst_ds, doc["name"], blob)
    if up is None:
        return None, False
    target = up["document_id"]
    on_upload(target)
    body = {
        "meta_fields": doc.get("meta_fields") or {},
        "enabled": 0 if str(doc.get("status", "1")) == "0" else 1,
    }
    if doc.get("parser_config"):
        body["parser_config"] = doc["parser_config"]
    try:
        _ok(
            dst_view._client.put(f"/datasets/{dst_ds}/documents/{target}", json=body),
            "PUT document",
        )
    except Exception:
        return target, False
    run = dst_view.parse_document(dst_ds, target, timeout_s=timeout_s, interval_s=2.0)
    return target, bool(run and run.get("run") == "DONE")


# -- items -------------------------------------------------------------------------------------


def _items(conn: sa.Connection, scope_id: str, kind: str) -> dict[str, dict]:
    rows = (
        conn.execute(
            sa.text(
                f"SELECT source_id, target_id, status, pass, detail FROM {_ITEMS} WHERE scope_id = :s AND kind = :k"
            ),
            {"s": scope_id, "k": kind},
        )
        .mappings()
        .all()
    )
    return {r["source_id"]: dict(r) for r in rows}


def _put_item(
    ctx: MigrateCtx,
    scope_id: str,
    kind: str,
    source_id: str,
    *,
    status: str,
    target_id: str | None = None,
    pass_no: int = 1,
    detail: dict | None = None,
) -> None:
    with ctx.store._begin(tenant=None, user=None) as conn:
        conn.execute(
            sa.text(
                f"INSERT INTO {_ITEMS} (scope_id, kind, source_id, target_id, pass, status, detail)"
                " VALUES (:s, :k, :src, :t, :p, :st, CAST(:d AS jsonb))"
                " ON CONFLICT (scope_id, kind, source_id) DO UPDATE SET target_id = EXCLUDED.target_id,"
                " pass = EXCLUDED.pass, status = EXCLUDED.status,"
                f" detail = {_ITEMS}.detail || EXCLUDED.detail, updated_at = now()"
            ),
            {
                "s": scope_id,
                "k": kind,
                "src": source_id,
                "t": target_id,
                "p": pass_no,
                "st": status,
                "d": json.dumps(detail or {}),
            },
        )


def _set_status(ctx: MigrateCtx, scope_id: str, old: str, new: str) -> None:
    with ctx.store._begin(tenant=None, user=None) as conn:
        conn.execute(
            sa.text(
                "UPDATE agents_memory.ragflow_tenants SET status = :new, status_changed_at = now()"
                " WHERE scope_id = :s AND status = :old"
            ),
            {"s": scope_id, "old": old, "new": new},
        )


def _rebind(conn: sa.Connection, scope_id: str, old: str, new: str) -> None:
    n = conn.execute(
        sa.text(
            "UPDATE agents_memory.scope_datasets SET dataset_id = :new"
            " WHERE scope_id = :s AND purpose = 'documents' AND dataset_id = :old"
        ),
        {"s": scope_id, "old": old, "new": new},
    ).rowcount
    if n != 1:
        raise _Refused("binding_changed")
