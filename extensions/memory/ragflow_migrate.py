"""Resumable two-pass migration of a workspace's documents into its own RAGFlow tenant (P10-9).

The legacy documents dataset lives in the shared service tenant. ``migrate_scope`` copies it
into the workspace tenant while traffic stays on legacy (pass 1), freezes writes by setting
``migrating``, waits ``settle_s``, copies what changed (pass 2), then cuts over in one
transaction: compare-and-set the ``scope_datasets`` binding, remap annotations, set ``active``.
Progress is kept in ``agents_memory.ragflow_migration_items`` (0016), so a re-run resumes;
``copied``, ``skipped`` and ``deleted`` items are never redone. Memory projections
(``<uuid>.txt`` whose ``meta_fields.event_id`` is that uuid, as ``upsert_memory`` writes) are not
copied: they live in the hidden memory datasets (P3-3). Any other document, whatever its name, is.
``rollback_scope`` reverses a cutover; ``purge_legacy`` deletes a verified legacy dataset.
Every command is a dry run unless ``apply=True``; a dry run sends no write to RAGFlow or SQL.
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import sqlalchemy as sa

from . import db
from ._dsn import MIGRATE_DSN_ENV, resolve_dsn
from .move_projections import _event_stem
from .ragflow_tenants import scope_lock

_ITEMS = "agents_memory.ragflow_migration_items"
_DONE = ("copied", "skipped", "deleted")
_PAGE = 100  # RAGFlow's REST_API_MAX_PAGE_SIZE
# Native objects a rollback never deletes: (kind, list path, list key, name field).
_STRANDED = (("agent", "/agents", "canvas", "title"), ("memory", "/memories", "memory_list", "name"),
             ("file", "/files", "files", "name"), ("chat", "/chats", "chats", "name"),
             ("search", "/searches", "search_apps", "name"), ("dataset", "/datasets", None, "name"))


def _engine() -> sa.Engine:
    """The owner (am_migrate) engine for the migration commands: they walk every scope (decision 16)."""
    return db.create_engine(resolve_dsn(MIGRATE_DSN_ENV))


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
        data = _ok(view._client.get(path, params={**params, "page": page, "page_size": _PAGE}), f"GET {path}")
        batch = (data if key is None else (data or {}).get(key)) or []
        rows.extend(batch)
        if len(batch) < _PAGE:
            return rows
    raise RuntimeError(f"RAGFlow GET {path}: pagination guard tripped")


def _is_projection(doc: dict) -> bool:
    """A memory projection: the name and the projection writer's meta_fields agree (a user file can only match by name)."""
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


def _copy_one(src_view: Any, src_ds: str, doc: dict, dst_view: Any, dst_ds: str, timeout_s: float,
              on_upload: Callable[[str], None]) -> tuple[str | None, bool]:
    """Download, upload, copy meta/parser config/enabled, parse. Returns (target id, parsed DONE)."""
    blob = src_view.download_document(src_ds, doc["id"])
    if blob is None:
        return None, False
    up = dst_view.upload_document(dst_ds, doc["name"], blob)
    if up is None:
        return None, False
    target = up["document_id"]
    on_upload(target)
    body = {"meta_fields": doc.get("meta_fields") or {}, "enabled": 0 if str(doc.get("status", "1")) == "0" else 1}
    if doc.get("parser_config"):
        body["parser_config"] = doc["parser_config"]
    try:
        _ok(dst_view._client.put(f"/datasets/{dst_ds}/documents/{target}", json=body), "PUT document")
    except Exception:
        return target, False
    run = dst_view.parse_document(dst_ds, target, timeout_s=timeout_s, interval_s=2.0)
    return target, bool(run and run.get("run") == "DONE")


# -- items -------------------------------------------------------------------------------------


def _items(conn: sa.Connection, scope_id: str, kind: str) -> dict[str, dict]:
    rows = conn.execute(sa.text(
        f"SELECT source_id, target_id, status, pass, detail FROM {_ITEMS} WHERE scope_id = :s AND kind = :k"),
        {"s": scope_id, "k": kind}).mappings().all()
    return {r["source_id"]: dict(r) for r in rows}


def _put_item(ctx: MigrateCtx, scope_id: str, kind: str, source_id: str, *, status: str,
              target_id: str | None = None, pass_no: int = 1, detail: dict | None = None) -> None:
    with ctx.store._begin(tenant=None, user=None) as conn:
        conn.execute(sa.text(
            f"INSERT INTO {_ITEMS} (scope_id, kind, source_id, target_id, pass, status, detail)"
            " VALUES (:s, :k, :src, :t, :p, :st, CAST(:d AS jsonb))"
            " ON CONFLICT (scope_id, kind, source_id) DO UPDATE SET target_id = EXCLUDED.target_id,"
            " pass = EXCLUDED.pass, status = EXCLUDED.status,"
            f" detail = {_ITEMS}.detail || EXCLUDED.detail, updated_at = now()"),
            {"s": scope_id, "k": kind, "src": source_id, "t": target_id, "p": pass_no, "st": status,
             "d": json.dumps(detail or {})})


def _set_status(ctx: MigrateCtx, scope_id: str, old: str, new: str) -> None:
    with ctx.store._begin(tenant=None, user=None) as conn:
        conn.execute(sa.text(
            "UPDATE agents_memory.ragflow_tenants SET status = :new, status_changed_at = now()"
            " WHERE scope_id = :s AND status = :old"), {"s": scope_id, "old": old, "new": new})


def _rebind(conn: sa.Connection, scope_id: str, old: str, new: str) -> None:
    n = conn.execute(sa.text(
        "UPDATE agents_memory.scope_datasets SET dataset_id = :new"
        " WHERE scope_id = :s AND purpose = 'documents' AND dataset_id = :old"),
        {"s": scope_id, "old": old, "new": new}).rowcount
    if n != 1:
        raise _Refused("binding_changed")


# -- plan and copy -----------------------------------------------------------------------------


def plan_scope(ctx: MigrateCtx, scope_id: str) -> MigrationPlan:
    """Counts only, through service-key GETs; writes nothing."""
    legacy = ctx.store.bound_dataset_id(scope_id)
    if legacy is None:
        raise LookupError("the workspace has no legacy documents dataset")
    docs = _docs(ctx.index, legacy)
    real = [d for d in docs if not _is_projection(d)]
    chats, searches = _legacy_refs(ctx.index, legacy)
    return MigrationPlan(scope_id, legacy, len(real), sum(int(d.get("size") or 0) for d in real),
                         len(docs) - len(real), len(chats), len(searches))


def copy_documents(ctx: MigrateCtx, scope_id: str, source_ds: str, target_ds: str, *,
                   pass_no: int) -> dict[str, int]:
    """Copy source documents not yet done; pass 2 also deletes targets whose source is gone."""
    svc, tv = ctx.index, _tenant_view(ctx, scope_id)
    out = dict.fromkeys(("copied", "skipped", "failed", "deleted"), 0)
    with ctx.store._connect(tenant=None, user=None) as conn:
        items = {k: v for k, v in _items(conn, scope_id, "document").items() if not v["detail"].get("direction")}
    source = [d for d in _docs(svc, source_ds) if not _is_projection(d)]
    targets = _docs(tv, target_ds)
    for item in items.values():  # a half-done copy is redone from scratch
        if item["status"] in ("pending", "failed") and item["target_id"]:
            tv.delete_corpus_document(target_ds, item["target_id"])
            targets = [t for t in targets if t["id"] != item["target_id"]]
    claimed = {i["target_id"] for i in items.values() if i["status"] in _DONE}
    reuse = {(t["name"], int(t.get("size") or 0)): t for t in targets if t["id"] not in claimed}
    for doc in source:
        if (items.get(doc["id"]) or {}).get("status") in _DONE:
            continue
        same = reuse.pop((doc["name"], int(doc.get("size") or 0)), None)
        if same is not None:
            done = same.get("run") == "DONE" or (
                (tv.parse_document(target_ds, same["id"], timeout_s=ctx.parse_timeout_s) or {}).get("run") == "DONE")
            _put_item(ctx, scope_id, "document", doc["id"], target_id=same["id"], pass_no=pass_no,
                      status="skipped" if done else "failed")
            out["skipped" if done else "failed"] += 1
            continue
        _put_item(ctx, scope_id, "document", doc["id"], status="pending", pass_no=pass_no)
        target, done = _copy_one(svc, source_ds, doc, tv, target_ds, ctx.parse_timeout_s, lambda t, d=doc: _put_item(
            ctx, scope_id, "document", d["id"], target_id=t, status="pending", pass_no=pass_no))
        _put_item(ctx, scope_id, "document", doc["id"], target_id=target, pass_no=pass_no,
                  status="copied" if done else "failed")
        out["copied" if done else "failed"] += 1
    if pass_no == 2:
        alive = {d["id"] for d in source}
        for src, item in items.items():
            if src in alive or item["status"] == "deleted":
                continue
            if item["target_id"] and not tv.delete_corpus_document(target_ds, item["target_id"]):
                out["failed"] += 1
                continue
            _put_item(ctx, scope_id, "document", src, target_id=item["target_id"], pass_no=2, status="deleted")
            out["deleted"] += 1
    return out


def _target_dataset(ctx: MigrateCtx, scope_id: str, legacy: str) -> str:
    """The workspace tenant's documents dataset, created once with the legacy settings."""
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = _items(conn, scope_id, "dataset")
    if (datasets.get(legacy) or {}).get("target_id"):
        return datasets[legacy]["target_id"]
    tv, name = _tenant_view(ctx, scope_id), ctx.index._dataset_name(scope_id)
    _put_item(ctx, scope_id, "dataset", legacy, status="pending")
    target = tv._lookup_legacy_dataset(name)  # a crash after the POST left one behind
    if target is None:
        src = _dataset(ctx.index, legacy)
        parser = dict(src.get("parser_config") or {})
        if "tag_kb_ids" in parser:  # tag datasets are remapped through items, else dropped
            mapped = [datasets[t]["target_id"] for t in parser["tag_kb_ids"] or []
                      if (datasets.get(t) or {}).get("target_id")]
            parser["tag_kb_ids"] = mapped
            if not mapped:
                parser.pop("tag_kb_ids")
        body = {"name": name, "chunk_method": src.get("chunk_method") or "naive", "permission": "me"}
        if parser:
            body["parser_config"] = parser
        target = str(_ok(tv._client.post("/datasets", json=body), "POST /datasets")["id"])
    _put_item(ctx, scope_id, "dataset", legacy, target_id=target, status="copied")
    return target


def _failed_items(ctx: MigrateCtx, scope_id: str) -> int:
    with ctx.store._connect(tenant=None, user=None) as conn:
        return conn.execute(sa.text(
            f"SELECT count(*) FROM {_ITEMS} WHERE scope_id = :s AND kind = 'document'"
            " AND status NOT IN ('copied','skipped','deleted')"), {"s": scope_id}).scalar_one()


# -- migrate, rollback, purge ------------------------------------------------------------------


def migrate_scope(ctx: MigrateCtx, scope_id: str, *, apply: bool, settle_s: float = 10.0) -> dict:
    row = ctx.tenants.status_of(scope_id)
    if row is not None and row.status == "active":
        return {"scope_id": scope_id, "status": "active", "already": True}
    plan = plan_scope(ctx, scope_id)
    out: dict[str, Any] = {"scope_id": scope_id, "plan": asdict(plan), "apply": apply}
    if not apply:
        return {**out, "status": row.status if row else None}
    row = ctx.tenants.ensure_tenant(scope_id, activate=False)
    if row is None or row.status not in ("ready", "migrating"):
        return {**out, "status": row.status if row else None, "error": "tenant_not_ready"}
    legacy = plan.legacy_dataset_id
    with scope_lock(ctx.store, scope_id) as got:
        if not got:
            return {**out, "status": row.status, "error": "busy"}
        target = _target_dataset(ctx, scope_id, legacy)
        out["dataset_id"] = target
        if row.status == "ready":
            out["pass1"] = copy_documents(ctx, scope_id, legacy, target, pass_no=1)
            _set_status(ctx, scope_id, "ready", "migrating")
            ctx.sleep(settle_s)  # in-flight legacy writes finish before pass 2
        out["pass2"] = copy_documents(ctx, scope_id, legacy, target, pass_no=2)
        if _failed_items(ctx, scope_id):
            return {**out, "status": "migrating", "error": "items_failed"}
        try:
            with ctx.store._begin(tenant=None, user=None) as conn:
                _rebind(conn, scope_id, legacy, target)
                conn.execute(sa.text(
                    "UPDATE agents_memory.document_annotations a SET dataset_id = :t, document_id = i.target_id"
                    f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document'"
                    " AND i.status IN ('copied','skipped') AND i.target_id IS NOT NULL"
                    " AND a.tenant = :s AND a.dataset_id = :legacy AND a.document_id = i.source_id"),
                    {"s": scope_id, "t": target, "legacy": legacy})
                conn.execute(sa.text("UPDATE agents_memory.ragflow_tenants SET status = 'active',"
                                     " status_changed_at = now() WHERE scope_id = :s AND status = 'migrating'"),
                             {"s": scope_id})
        except _Refused as exc:
            return {**out, "status": "migrating", "error": str(exc)}
    return {**out, "status": "active"}


def _stranded(tv: Any, target: str) -> list[dict]:
    out = []
    for kind, path, key, name in _STRANDED:
        for obj in _list(tv, path, key):
            if (kind == "dataset" and obj.get("id") == target) or str(obj.get(name) or "").startswith("."):
                continue  # the migrated dataset itself; RAGFlow's system folders
            out.append({"kind": kind, "id": obj.get("id"), "name": obj.get(name)})
    return out


def rollback_scope(ctx: MigrateCtx, scope_id: str, *, apply: bool, settle_s: float = 10.0) -> dict:
    """Re-bind the legacy dataset; native documents created after cutover are copied back first."""
    row = ctx.tenants.status_of(scope_id)
    if row is None or row.status not in ("active", "migrating"):
        return {"scope_id": scope_id, "status": row.status if row else None, "error": "not_migrated"}
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = {k: v for k, v in _items(conn, scope_id, "dataset").items() if v["target_id"]}
        docs = _items(conn, scope_id, "document")
    bound = ctx.store.bound_dataset_id(scope_id)
    legacy = next((k for k, v in datasets.items() if v["target_id"] == bound), None)
    if row.status == "migrating" and legacy is None:  # cutover never happened: the binding is still legacy
        if apply:
            _set_status(ctx, scope_id, "migrating", "ready")
        return {"scope_id": scope_id, "status": "ready" if apply else "migrating", "copied_back": 0, "stranded": []}
    if legacy is None:
        return {"scope_id": scope_id, "status": "active", "error": "binding_changed"}
    if datasets[legacy]["detail"].get("purged"):  # nothing to copy back into or re-bind
        return {"scope_id": scope_id, "status": row.status, "error": "legacy_purged"}
    tv, svc = _tenant_view(ctx, scope_id), ctx.index
    mapped = {i["target_id"] for i in docs.values() if not i["detail"].get("direction") and i["status"] in _DONE}
    mapped |= {s for s, i in docs.items() if i["detail"].get("direction") == "back" and i["status"] == "copied"}
    out: dict[str, Any] = {"scope_id": scope_id, "legacy_dataset_id": legacy, "copied_back": 0, "failed": 0}
    out["stranded"] = _stranded(tv, bound)
    if not apply:
        native = [d for d in _docs(tv, bound) if d["id"] not in mapped]
        return {**out, "status": "active", "copied_back": len(native)}
    _set_status(ctx, scope_id, "active", "migrating")  # a no-op when resuming a failed rollback
    ctx.sleep(settle_s)
    back = {"direction": "back"}
    for doc in _docs(tv, bound):
        if doc["id"] in mapped:
            continue
        _put_item(ctx, scope_id, "document", doc["id"], status="pending", detail=back)
        target, done = _copy_one(tv, bound, doc, svc, legacy, ctx.parse_timeout_s, lambda t, d=doc: _put_item(
            ctx, scope_id, "document", d["id"], target_id=t, status="pending", detail=back))
        _put_item(ctx, scope_id, "document", doc["id"], target_id=target, detail=back,
                  status="copied" if done else "failed")
        out["copied_back" if done else "failed"] += 1
    if out["failed"]:
        return {**out, "status": "migrating", "error": "items_failed"}
    try:
        with ctx.store._begin(tenant=None, user=None) as conn:
            _rebind(conn, scope_id, bound, legacy)
            p = {"s": scope_id, "native": bound, "legacy": legacy}
            conn.execute(sa.text(  # forward copies: native target -> legacy source
                "UPDATE agents_memory.document_annotations a SET dataset_id = :legacy, document_id = i.source_id"
                f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document' AND i.status IN ('copied','skipped')"
                " AND COALESCE(i.detail->>'direction', '') <> 'back' AND i.target_id = a.document_id"
                " AND a.tenant = :s AND a.dataset_id = :native"), p)
            conn.execute(sa.text(  # copied back: native source -> legacy copy
                "UPDATE agents_memory.document_annotations a SET dataset_id = :legacy, document_id = i.target_id"
                f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document' AND i.status = 'copied'"
                " AND i.detail->>'direction' = 'back' AND i.source_id = a.document_id"
                " AND a.tenant = :s AND a.dataset_id = :native"), p)
            conn.execute(sa.text("UPDATE agents_memory.ragflow_tenants SET status = 'ready',"
                                 " status_changed_at = now() WHERE scope_id = :s AND status = 'migrating'"),
                         {"s": scope_id})
    except _Refused as exc:
        return {**out, "status": "migrating", "error": str(exc)}
    return {**out, "status": "ready"}


def purge_legacy(ctx: MigrateCtx, scope_id: str, *, apply: bool) -> dict:
    """Delete the legacy documents dataset once the scope is ``active`` and every item is done."""
    row = ctx.tenants.status_of(scope_id)
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = _items(conn, scope_id, "dataset")
    bound = ctx.store.bound_dataset_id(scope_id)
    legacy = next((k for k, v in datasets.items() if v["target_id"] == bound and v["target_id"]), None)
    out: dict[str, Any] = {"scope_id": scope_id, "legacy_dataset_id": legacy}
    if row is None or row.status != "active" or legacy is None:
        return {**out, "action": "refused", "reason": "not_active"}
    if datasets[legacy]["detail"].get("purged"):
        return {**out, "action": "already_purged"}
    if _failed_items(ctx, scope_id):
        return {**out, "action": "refused", "reason": "items_not_done"}
    if not apply:
        return {**out, "action": "would_delete"}
    if not ctx.index.delete_dataset(legacy):
        return {**out, "action": "refused", "reason": "ragflow_unavailable"}
    _put_item(ctx, scope_id, "dataset", legacy, target_id=bound, status="copied", detail={"purged": True})
    return {**out, "action": "deleted"}


def legacy_scopes(store: Any) -> list[str]:
    """Scopes whose documents binding is still in the shared tenant (``status_counts``' legacy)."""
    with store._connect(tenant=None, user=None) as conn:
        return list(conn.execute(sa.text(
            "SELECT d.scope_id FROM agents_memory.scope_datasets d"
            " LEFT JOIN agents_memory.ragflow_tenants t USING (scope_id)"
            " WHERE d.is_default AND (t.status IS NULL OR t.status NOT IN ('active', 'retiring', 'retired'))"
            " ORDER BY d.scope_id")).scalars())


def migrated_scopes(store: Any) -> list[str]:
    with store._connect(tenant=None, user=None) as conn:
        return list(conn.execute(sa.text(
            f"SELECT DISTINCT scope_id FROM {_ITEMS} WHERE kind = 'dataset' ORDER BY scope_id")).scalars())
