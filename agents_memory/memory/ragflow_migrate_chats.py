"""Chats, searches and chat history into a workspace's own RAGFlow tenant (P10-10).

Runs after the documents cutover of ``ragflow_migrate.migrate_scope`` (the CLI ``migrate``
command calls it for every scope it touches). Legacy chats and searches live in the shared
service tenant and carry the gateway's owner marker (``gateway/ownership.py``). Only objects
owned by a *current* member (``memberships``, never ``membership_events``) move:

- a chat or search over the legacy dataset is recreated in the workspace tenant over the new
  dataset; team objects keep the owner marker (the gateway keeps them private per account),
  personal objects lose it. Model ids fall back to the tenant default.
- each chat's conversations are exported as one Markdown file into the owner's personal
  Files folder ``LABELS["MIGRATED_CHAT_HISTORY"]``; RAGFlow cannot recreate messages.
- an object whose marker matches no current member is ``unattributed``: neither recreated
  nor exported. A chat reading another workspace's dataset is skipped (``spans_workspaces``).

Progress is kept as ``chat``, ``search`` and ``chat_history`` items, so a re-run resumes and
never redoes a finished object. Without ``apply`` nothing is written anywhere.
"""

from __future__ import annotations

import io
from typing import Any

import sqlalchemy as sa

from agents_memory.platform.gateway.ownership import (
    chat_owner_marker,
    strip_chat_owner,
    strip_search_owner_from_record,
    workspace_owner_marker,
)

from .error_catalog import LABELS
from .ragflow_migrate import (
    MigrateCtx,
    _engine,  # noqa: F401 -- the chats step shares the migrators' owner engine
    _items,
    _legacy_refs,
    _list,
    _ok,
    _put_item,
    _tenant_view,
)

_FOLDER = " ".join(LABELS["MIGRATED_CHAT_HISTORY"])
# Service-tenant ids and model rows mean nothing in the workspace tenant; RAGFlow fills its defaults.
_DROP = frozenset(
    {
        "id",
        "tenant_id",
        "created_by",
        "create_time",
        "create_date",
        "update_time",
        "update_date",
        "status",
        "kb_names",
        "dataset_ids",
        "llm_id",
        "tenant_llm_id",
        "rerank_id",
        "tenant_rerank_id",
    }
)


def _members(ctx: MigrateCtx, scope_id: str) -> list[str]:
    """Current members only; a personal scope's only member is its owner."""
    if not scope_id.startswith("team_"):
        return [scope_id]
    with ctx.store._connect(tenant=None, user=None) as conn:
        return list(
            conn.execute(
                sa.text(
                    "SELECT user_id FROM agents_memory.memberships WHERE tenant = :t ORDER BY user_id"
                ),
                {"t": scope_id},
            ).scalars()
        )


def _owner(record: dict, markers: dict[str, str]) -> str | None:
    description = str(record.get("description") or "")
    return next((user for marker, user in markers.items() if description.startswith(marker)), None)


def _status(items: dict[str, dict], source_id: str) -> str | None:
    return (items.get(source_id) or {}).get("status")


def _recreate(
    ctx: MigrateCtx,
    scope_id: str,
    tv: Any,
    kind: str,
    source_id: str,
    path: str,
    key: str,
    body: dict,
    items: dict[str, dict],
) -> None:
    target = None
    if _status(items, source_id) == "pending":  # a crash after the POST left one behind
        claimed = {i["target_id"] for i in items.values() if i["target_id"]}
        target = next(
            (
                r["id"]
                for r in _list(tv, path, key)
                if r.get("name") == body["name"] and r["id"] not in claimed
            ),
            None,
        )
    if target is None:
        _put_item(ctx, scope_id, kind, source_id, status="pending")
        data = _ok(tv._client.post(path, json=body), f"POST {path}")
        target = data.get("id") or data.get("search_id")
    _put_item(ctx, scope_id, kind, source_id, target_id=str(target), status="copied")


def export_history(ctx: MigrateCtx, chat: dict, member_scope: str, *, apply: bool) -> str | None:
    """Upload the chat's conversations as one Markdown file into the member's personal Files.

    Returns the file id; ``None`` on a dry run or when the chat has no conversation.
    """
    if not apply:
        return None
    sessions = _list(ctx.index, f"/chats/{chat['id']}/sessions", None)
    if not sessions:
        return None
    token = ctx.tenants.token_for(member_scope)
    if token is None:
        raise LookupError("the member's personal tenant is not active")
    plain = strip_chat_owner({"data": dict(chat)}, chat_owner_marker(member_scope))["data"]
    title = str(plain.get("name") or "chat")
    lines = [f"# {title}", ""]
    for session in sessions:
        lines += [
            f"## {session.get('name') or session.get('id')} {session.get('create_date') or ''}".rstrip(),
            "",
        ]
        for msg in session.get("messages") or []:
            lines += [f"**{msg.get('role', '')}**:", "", str(msg.get("content") or ""), ""]
    # RAGFlow creates the folders named in a "/"-separated upload filename under the Files root.
    name = f"{_FOLDER}/{title.replace('/', '-').replace(chr(92), '-')}-{chat['id'][:8]}.md"
    files = {"file": (name, io.BytesIO("\n".join(lines).encode()), "text/markdown")}
    data = _ok(ctx.index._client_for_token(token).post("/files", files=files), "POST /files")
    return str(data[0]["id"])


def migrate_chats(ctx: MigrateCtx, scope_id: str, old_ds: str, new_ds: str, *, apply: bool) -> dict:
    personal = not scope_id.startswith("team_")
    members = _members(ctx, scope_id)  # each marker once per scope
    chat_marks = {chat_owner_marker(u): u for u in members}
    search_marks = {workspace_owner_marker("search", u): u for u in members}
    with ctx.store._connect(tenant=None, user=None) as conn:
        done = {kind: _items(conn, scope_id, kind) for kind in ("chat", "search", "chat_history")}
        docs = {
            s: i["target_id"]
            for s, i in _items(conn, scope_id, "document").items()
            if i["status"] in ("copied", "skipped")
            and i["target_id"]
            and not i["detail"].get("direction")
        }
    chats, searches = _legacy_refs(ctx.index, old_ds)
    out: dict[str, Any] = {
        "chats": 0,
        "searches": 0,
        "exported": 0,
        "unattributed": 0,
        "skipped": [],
    }
    tv = _tenant_view(ctx, scope_id) if apply else None
    for chat in chats:
        if set(chat.get("dataset_ids") or []) - {old_ds}:
            out["skipped"].append({"id": chat["id"], "reason": "spans_workspaces"})
            continue
        owner = _owner(chat, chat_marks)
        if owner is None:
            out["unattributed"] += 1
            continue
        if _status(done["chat"], chat["id"]) != "copied":
            body = {k: v for k, v in chat.items() if k not in _DROP} | {"dataset_ids": [new_ds]}
            if personal:
                strip_chat_owner({"data": body}, chat_owner_marker(owner))
            try:
                if apply:
                    _recreate(
                        ctx, scope_id, tv, "chat", chat["id"], "/chats", "chats", body, done["chat"]
                    )
                out["chats"] += 1
            except (
                RuntimeError
            ):  # RAGFlow refused this chat; the item stays pending and a re-run retries
                out["skipped"].append({"id": chat["id"], "reason": "ragflow_error"})
        if _status(done["chat_history"], chat["id"]) in ("copied", "skipped"):
            continue
        if ctx.tenants.token_for(owner) is None:  # a later re-run exports it
            out["skipped"].append({"id": chat["id"], "reason": "personal_tenant_not_active"})
            continue
        file_id = export_history(ctx, chat, owner, apply=apply)
        if apply:
            _put_item(
                ctx,
                scope_id,
                "chat_history",
                chat["id"],
                target_id=file_id,
                status="copied" if file_id else "skipped",
            )
        out["exported"] += 1 if file_id or not apply else 0
    for search in searches:
        config = dict(search.get("search_config") or {})
        if set(config.get("kb_ids") or []) - {old_ds}:
            out["skipped"].append({"id": search["id"], "reason": "spans_workspaces"})
            continue
        owner = _owner(search, search_marks)
        if owner is None:
            out["unattributed"] += 1
            continue
        if _status(done["search"], search["id"]) == "copied":
            continue
        config["kb_ids"] = [new_ds]
        if config.get("doc_ids"):
            config["doc_ids"] = [docs[d] for d in config["doc_ids"] if d in docs]
        if "chat_id" in config:
            config["chat_id"] = ""  # a service-tenant model row; the tenant default answers
        body = {
            "name": search["name"],
            "description": search.get("description") or "",
            "search_config": config,
        }
        if personal:
            strip_search_owner_from_record(body, workspace_owner_marker("search", owner))
        try:
            if apply:
                _recreate(
                    ctx,
                    scope_id,
                    tv,
                    "search",
                    search["id"],
                    "/searches",
                    "search_apps",
                    body,
                    done["search"],
                )
            out["searches"] += 1
        except RuntimeError:
            out["skipped"].append({"id": search["id"], "reason": "ragflow_error"})
    return out


def cutover_pair(ctx: MigrateCtx, scope_id: str) -> tuple[str, str] | None:
    """(legacy, native) documents dataset ids of a cut-over scope, from its ``dataset`` item."""
    bound = ctx.store.bound_dataset_id(scope_id)
    with ctx.store._connect(tenant=None, user=None) as conn:
        datasets = _items(conn, scope_id, "dataset")
    return next(
        ((legacy, bound) for legacy, i in datasets.items() if bound and i["target_id"] == bound),
        None,
    )
