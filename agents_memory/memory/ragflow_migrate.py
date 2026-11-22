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

from dataclasses import asdict
from typing import Any

import sqlalchemy as sa

from .ragflow_migrate_base import (  # noqa: F401  (re-export: the chats step, the CLI and tests)
    _DONE,
    _ITEMS,
    _PAGE,
    _STRANDED,
    MigrateCtx,
    MigrationPlan,
    _copy_one,
    _dataset,
    _docs,
    _engine,
    _is_projection,
    _items,
    _legacy_refs,
    _list,
    _ok,
    _put_item,
    _rebind,
    _Refused,
    _set_status,
    _tenant_view,
)
from .ragflow_tenants import scope_lock

# -- plan and copy -----------------------------------------------------------------------------


def plan_scope(ctx: MigrateCtx, scope_id: str) -> MigrationPlan:
    """Counts only, through service-key GETs; writes nothing."""
    legacy = ctx.store.bound_dataset_id(scope_id)
    if legacy is None:
        raise LookupError("the workspace has no legacy documents dataset")
    docs = _docs(ctx.index, legacy)
    real = [d for d in docs if not _is_projection(d)]
    chats, searches = _legacy_refs(ctx.index, legacy)
    return MigrationPlan(
        scope_id,
        legacy,
        len(real),
        sum(int(d.get("size") or 0) for d in real),
        len(docs) - len(real),
        len(chats),
        len(searches),
    )


def copy_documents(
    ctx: MigrateCtx, scope_id: str, source_ds: str, target_ds: str, *, pass_no: int
) -> dict[str, int]:
    """Copy source documents not yet done; pass 2 also deletes targets whose source is gone."""
    svc, tv = ctx.index, _tenant_view(ctx, scope_id)
    out = dict.fromkeys(("copied", "skipped", "failed", "deleted"), 0)
    with ctx.store._connect(tenant=None, user=None) as conn:
        items = {
            k: v
            for k, v in _items(conn, scope_id, "document").items()
            if not v["detail"].get("direction")
        }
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
                (tv.parse_document(target_ds, same["id"], timeout_s=ctx.parse_timeout_s) or {}).get(
                    "run"
                )
                == "DONE"
            )
            _put_item(
                ctx,
                scope_id,
                "document",
                doc["id"],
                target_id=same["id"],
                pass_no=pass_no,
                status="skipped" if done else "failed",
            )
            out["skipped" if done else "failed"] += 1
            continue
        _put_item(ctx, scope_id, "document", doc["id"], status="pending", pass_no=pass_no)
        target, done = _copy_one(
            svc,
            source_ds,
            doc,
            tv,
            target_ds,
            ctx.parse_timeout_s,
            lambda t, d=doc: _put_item(
                ctx, scope_id, "document", d["id"], target_id=t, status="pending", pass_no=pass_no
            ),
        )
        _put_item(
            ctx,
            scope_id,
            "document",
            doc["id"],
            target_id=target,
            pass_no=pass_no,
            status="copied" if done else "failed",
        )
        out["copied" if done else "failed"] += 1
    if pass_no == 2:
        alive = {d["id"] for d in source}
        for src, item in items.items():
            if src in alive or item["status"] == "deleted":
                continue
            if item["target_id"] and not tv.delete_corpus_document(target_ds, item["target_id"]):
                out["failed"] += 1
                continue
            _put_item(
                ctx,
                scope_id,
                "document",
                src,
                target_id=item["target_id"],
                pass_no=2,
                status="deleted",
            )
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
            mapped = [
                datasets[t]["target_id"]
                for t in parser["tag_kb_ids"] or []
                if (datasets.get(t) or {}).get("target_id")
            ]
            parser["tag_kb_ids"] = mapped
            if not mapped:
                parser.pop("tag_kb_ids")
        body = {
            "name": name,
            "chunk_method": src.get("chunk_method") or "naive",
            "permission": "me",
        }
        if parser:
            body["parser_config"] = parser
        target = str(_ok(tv._client.post("/datasets", json=body), "POST /datasets")["id"])
    _put_item(ctx, scope_id, "dataset", legacy, target_id=target, status="copied")
    return target


def _failed_items(ctx: MigrateCtx, scope_id: str) -> int:
    with ctx.store._connect(tenant=None, user=None) as conn:
        return conn.execute(
            sa.text(
                f"SELECT count(*) FROM {_ITEMS} WHERE scope_id = :s AND kind = 'document'"
                " AND status NOT IN ('copied','skipped','deleted')"
            ),
            {"s": scope_id},
        ).scalar_one()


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
                conn.execute(
                    sa.text(
                        "UPDATE agents_memory.document_annotations a SET dataset_id = :t, document_id = i.target_id"
                        f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document'"
                        " AND i.status IN ('copied','skipped') AND i.target_id IS NOT NULL"
                        " AND a.tenant = :s AND a.dataset_id = :legacy AND a.document_id = i.source_id"
                    ),
                    {"s": scope_id, "t": target, "legacy": legacy},
                )
                conn.execute(
                    sa.text(
                        "UPDATE agents_memory.ragflow_tenants SET status = 'active',"
                        " status_changed_at = now() WHERE scope_id = :s AND status = 'migrating'"
                    ),
                    {"s": scope_id},
                )
        except _Refused as exc:
            return {**out, "status": "migrating", "error": str(exc)}
    return {**out, "status": "active"}


def _stranded(tv: Any, target: str) -> list[dict]:
    out = []
    for kind, path, key, name in _STRANDED:
        for obj in _list(tv, path, key):
            if (kind == "dataset" and obj.get("id") == target) or str(
                obj.get(name) or ""
            ).startswith("."):
                continue  # the migrated dataset itself; RAGFlow's system folders
            out.append({"kind": kind, "id": obj.get("id"), "name": obj.get(name)})
    return out


def rollback_scope(ctx: MigrateCtx, scope_id: str, *, apply: bool, settle_s: float = 10.0) -> dict:
    """Re-bind the legacy dataset; native documents created after cutover are copied back first."""
    row = ctx.tenants.status_of(scope_id)
    if row is None or row.status not in ("active", "migrating"):
        return {
            "scope_id": scope_id,
            "status": row.status if row else None,
            "error": "not_migrated",
        }
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = {k: v for k, v in _items(conn, scope_id, "dataset").items() if v["target_id"]}
        docs = _items(conn, scope_id, "document")
    bound = ctx.store.bound_dataset_id(scope_id)
    legacy = next((k for k, v in datasets.items() if v["target_id"] == bound), None)
    if (
        row.status == "migrating" and legacy is None
    ):  # cutover never happened: the binding is still legacy
        if apply:
            _set_status(ctx, scope_id, "migrating", "ready")
        return {
            "scope_id": scope_id,
            "status": "ready" if apply else "migrating",
            "copied_back": 0,
            "stranded": [],
        }
    if legacy is None:
        return {"scope_id": scope_id, "status": "active", "error": "binding_changed"}
    if datasets[legacy]["detail"].get("purged"):  # nothing to copy back into or re-bind
        return {"scope_id": scope_id, "status": row.status, "error": "legacy_purged"}
    tv, svc = _tenant_view(ctx, scope_id), ctx.index
    mapped = {
        i["target_id"]
        for i in docs.values()
        if not i["detail"].get("direction") and i["status"] in _DONE
    }
    mapped |= {
        s
        for s, i in docs.items()
        if i["detail"].get("direction") == "back" and i["status"] == "copied"
    }
    out: dict[str, Any] = {
        "scope_id": scope_id,
        "legacy_dataset_id": legacy,
        "copied_back": 0,
        "failed": 0,
    }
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
        target, done = _copy_one(
            tv,
            bound,
            doc,
            svc,
            legacy,
            ctx.parse_timeout_s,
            lambda t, d=doc: _put_item(
                ctx, scope_id, "document", d["id"], target_id=t, status="pending", detail=back
            ),
        )
        _put_item(
            ctx,
            scope_id,
            "document",
            doc["id"],
            target_id=target,
            detail=back,
            status="copied" if done else "failed",
        )
        out["copied_back" if done else "failed"] += 1
    if out["failed"]:
        return {**out, "status": "migrating", "error": "items_failed"}
    try:
        with ctx.store._begin(tenant=None, user=None) as conn:
            _rebind(conn, scope_id, bound, legacy)
            p = {"s": scope_id, "native": bound, "legacy": legacy}
            conn.execute(
                sa.text(  # forward copies: native target -> legacy source
                    "UPDATE agents_memory.document_annotations a SET dataset_id = :legacy, document_id = i.source_id"
                    f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document' AND i.status "
                    "IN ('copied','skipped')"
                    " AND COALESCE(i.detail->>'direction', '') <> 'back' AND i.target_id = a.document_id"
                    " AND a.tenant = :s AND a.dataset_id = :native"
                ),
                p,
            )
            conn.execute(
                sa.text(  # copied back: native source -> legacy copy
                    "UPDATE agents_memory.document_annotations a SET dataset_id = :legacy, document_id = i.target_id"
                    f" FROM {_ITEMS} i WHERE i.scope_id = :s AND i.kind = 'document' AND i.status = 'copied'"
                    " AND i.detail->>'direction' = 'back' AND i.source_id = a.document_id"
                    " AND a.tenant = :s AND a.dataset_id = :native"
                ),
                p,
            )
            conn.execute(
                sa.text(
                    "UPDATE agents_memory.ragflow_tenants SET status = 'ready',"
                    " status_changed_at = now() WHERE scope_id = :s AND status = 'migrating'"
                ),
                {"s": scope_id},
            )
    except _Refused as exc:
        return {**out, "status": "migrating", "error": str(exc)}
    return {**out, "status": "ready"}


def purge_legacy(ctx: MigrateCtx, scope_id: str, *, apply: bool) -> dict:
    """Delete the legacy documents dataset once the scope is ``active`` and every item is done."""
    row = ctx.tenants.status_of(scope_id)
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = _items(conn, scope_id, "dataset")
    bound = ctx.store.bound_dataset_id(scope_id)
    legacy = next(
        (k for k, v in datasets.items() if v["target_id"] == bound and v["target_id"]), None
    )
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
    _put_item(
        ctx, scope_id, "dataset", legacy, target_id=bound, status="copied", detail={"purged": True}
    )
    return {**out, "action": "deleted"}


def legacy_scopes(store: Any) -> list[str]:
    """Scopes whose documents binding is still in the shared tenant (``status_counts``' legacy)."""
    with store._connect(tenant=None, user=None) as conn:
        return list(
            conn.execute(
                sa.text(
                    "SELECT d.scope_id FROM agents_memory.scope_datasets d"
                    " LEFT JOIN agents_memory.ragflow_tenants t USING (scope_id)"
                    " WHERE d.is_default AND (t.status IS NULL OR t.status NOT IN ('active', 'retiring', 'retired'))"
                    " ORDER BY d.scope_id"
                )
            ).scalars()
        )


def migrated_scopes(store: Any) -> list[str]:
    with store._connect(tenant=None, user=None) as conn:
        return list(
            conn.execute(
                sa.text(
                    f"SELECT DISTINCT scope_id FROM {_ITEMS} WHERE kind = 'dataset' ORDER BY scope_id"
                )
            ).scalars()
        )
