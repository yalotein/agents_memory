"""Named document datasets of a workspace: owner-only create, rename and delete (P11-3, ARCH-09).

Names live in Postgres only (``scope_datasets.name``); RAGFlow sees the opaque name. A create
runs in two transactions around the RAGFlow call, both under one per-workspace advisory lock,
and deletes the new RAGFlow dataset when a re-check fails. A delete removes the RAGFlow
dataset first and touches Postgres only after RAGFlow said yes. The ledger never holds names.

``bind`` is an Engine (one committing transaction per step) or a Connection (savepoints
inside the caller's transaction: the rolled-back test recipe).
"""

from __future__ import annotations

import logging
import secrets
import unicodedata
import uuid
from contextlib import AbstractContextManager
from typing import Any, Literal

import sqlalchemy as sa

from agents_memory.auth.apikey import Identity

from . import scope_datasets as sd
from .error_catalog import DEFAULT_DATASET_NAME, Lang
from .errors import MemoryError, MemoryErrorCode, invalid_field
from .ragflow_index import acting
from .retention import _append_audit, _batch_scope
from .team_lifecycle import normalize_confirm_name

logger = logging.getLogger(__name__)

MAX_DATASETS_PER_WORKSPACE = 20
MAX_NAME_CHARS = 64
VERB_CREATED, VERB_RENAMED, VERB_DELETED = "dataset_created", "dataset_renamed", "dataset_deleted"
_RESERVED = {v.casefold() for v in DEFAULT_DATASET_NAME.values()}


def _err(code: str, **details: Any) -> MemoryError:
    return MemoryError(code=MemoryErrorCode[code], details=details or None)


def validate_name(name: str) -> str:
    """NFC, stripped, 1..64 characters, no control characters, not the default's name."""
    value = normalize_confirm_name(name if isinstance(name, str) else "")
    if not value:
        raise invalid_field("name", "required")
    if len(value) > MAX_NAME_CHARS:
        raise invalid_field("name", "too_long", max=MAX_NAME_CHARS)
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise invalid_field("name", "control_character")
    if value.casefold() in _RESERVED:
        raise _err("CONFLICT", reason="reserved_name")
    return value


def display_name(row: dict, lang: Lang) -> str:
    """The stored name, or the localized default label for an unnamed default."""
    return row.get("name") or DEFAULT_DATASET_NAME[lang]


def _tx(
    bind: sa.Engine | sa.Connection, identity: Identity
) -> AbstractContextManager[sa.Connection]:
    """One step in the workspace's checked RLS context (a non-member is refused there too)."""
    return _batch_scope(bind, tenant=identity.tenant, user=identity.user)


def workspace_role(conn: sa.Connection, identity: Identity) -> Literal["owner", "member"]:
    """The caller's role in the selected workspace, share-locked on this transaction."""
    if identity.tenant == identity.user:
        return "owner"
    role = conn.execute(
        sa.text(
            "SELECT m.role FROM agents_memory.memberships m"
            " JOIN agents_memory.teams t ON t.tenant = m.tenant AND t.archived_at IS NULL"
            " WHERE m.tenant = :t AND m.user_id = :u FOR SHARE OF m"
        ),
        {"t": identity.tenant, "u": identity.user},
    ).scalar_one_or_none()
    if role is None:
        raise _err("WORKSPACE_NOT_AVAILABLE")
    return role


def _require_owner(conn: sa.Connection, identity: Identity) -> None:
    if workspace_role(conn, identity) != "owner":
        raise _err("OWNER_REQUIRED")


def _lock(conn: sa.Connection, ws: str) -> None:
    conn.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtextextended('am.datasets:' || :ws, 0))"),
        {"ws": ws},
    )


def _name_holder(conn: sa.Connection, ws: str, name: str) -> str | None:
    return conn.execute(
        sa.text(
            "SELECT dataset_id FROM agents_memory.scope_datasets"
            " WHERE purpose = 'documents' AND workspace_id = :ws AND lower(name) = lower(:n)"
        ),
        {"ws": ws, "n": name},
    ).scalar_one_or_none()


def _check_room(conn: sa.Connection, identity: Identity, name: str) -> None:
    """Owner role, the per-workspace lock, the limit and a free name, in that order."""
    _require_owner(conn, identity)
    _lock(conn, identity.tenant)
    if sd.count_workspace_datasets(conn, identity.tenant) >= MAX_DATASETS_PER_WORKSPACE:
        raise _err("DATASET_LIMIT_REACHED")
    holder = _name_holder(conn, identity.tenant, name)
    if holder is not None:
        raise _err("CONFLICT", dataset_id=holder)


def _audit(
    conn: sa.Connection, identity: Identity, verb: str, dataset_id: str, key: str, **extra: Any
) -> None:
    ws = identity.tenant
    _append_audit(
        conn,
        tenant=ws,
        user_id=identity.user,
        investigation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"dataset:{ws}:{dataset_id}")),
        verb=verb,
        payload={"dataset_id": dataset_id, **extra},
        idempotency_key=key,
    )


def _public(row: dict) -> dict:
    return {"dataset_id": row["dataset_id"], "name": row["name"], "is_default": row["is_default"]}


def list_datasets(bind: sa.Engine | sa.Connection, identity: Identity) -> list[dict]:
    """Every visible dataset of the workspace, default first; any role."""
    with _tx(bind, identity) as conn:
        workspace_role(conn, identity)
        return [_public(r) for r in sd.list_workspace_datasets(conn, [identity.tenant])]


def create_dataset(
    bind: sa.Engine | sa.Connection, index: Any, identity: Identity, *, name: str
) -> dict:
    """Create a named dataset in RAGFlow and bind it; owner only, at most 20 per workspace."""
    name = validate_name(name)
    ws = identity.tenant
    with _tx(bind, identity) as conn:
        _check_room(conn, identity, name)
    key = secrets.token_hex(6)
    scoped = acting(index, identity.user).for_scope(
        ws, write=True
    )  # WORKSPACE_PREPARING propagates; nothing written yet
    try:
        if scoped.ensure_dataset(ws) is None:  # the default exists first, so it stays first
            raise RuntimeError("default_dataset_unavailable")
        new_id = scoped.create_documents_dataset(ws, key)
    except RuntimeError:
        raise _err("RAGFLOW_UNAVAILABLE") from None
    try:
        with _tx(bind, identity) as conn:
            _check_room(conn, identity, name)
            if not sd.insert_workspace_dataset(
                conn,
                workspace_id=ws,
                key=key,
                dataset_id=new_id,
                name=name,
                created_by=identity.user,
            ):
                raise _err("CONFLICT")
            _audit(conn, identity, VERB_CREATED, new_id, f"{VERB_CREATED}:{new_id}")
    except MemoryError:
        _drop_created(scoped, ws, new_id, key)
        raise
    return {"workspace_id": ws, "dataset_id": new_id, "name": name, "is_default": False}


def _drop_created(scoped: Any, ws: str, dataset_id: str, key: str) -> None:
    try:
        if scoped.delete_named_dataset(ws, dataset_id, created_key=key):
            return
    except Exception as exc:
        logger.warning("dataset cleanup for %r raised %s", ws, type(exc).__name__)
    logger.warning("dataset cleanup for %r left RAGFlow dataset %s", ws, dataset_id)


def rename_dataset(
    bind: sa.Engine | sa.Connection, identity: Identity, dataset_id: str, *, name: str
) -> dict:
    """Rename a dataset of the workspace in Postgres only; owner only."""
    with _tx(bind, identity) as conn:
        _require_owner(conn, identity)
        name = validate_name(name)
        row = sd.rename_workspace_dataset(
            conn, workspace_id=identity.tenant, dataset_id=dataset_id, name=name
        )
        _audit(
            conn, identity, VERB_RENAMED, dataset_id, f"{VERB_RENAMED}:{dataset_id}:{uuid.uuid4()}"
        )
    return {"workspace_id": identity.tenant, **_public(row)}


def delete_dataset(
    bind: sa.Engine | sa.Connection,
    index: Any,
    identity: Identity,
    dataset_id: str,
    *,
    confirm_name: str,
) -> dict:
    """Delete a named dataset, confirmed by its name: RAGFlow first, then the row and its annotations."""
    ws = identity.tenant
    with _tx(bind, identity) as conn:
        _require_owner(conn, identity)
        row = (
            sd.get_workspace_dataset(conn, ws, dataset_id) if isinstance(dataset_id, str) else None
        )
        if row is None:
            raise _err("NOT_FOUND", object="dataset")
        if row["is_default"]:
            raise _err("CONFLICT", reason="default_dataset")
        if normalize_confirm_name(confirm_name) != normalize_confirm_name(row["name"] or ""):
            raise invalid_field("confirm_name", "mismatch")
    scoped = acting(index, identity.user).for_scope(ws, write=True)
    try:
        ok = scoped.delete_named_dataset(ws, row["dataset_id"])
    except MemoryError:
        raise
    except Exception as exc:
        logger.warning("delete_dataset(%r) raised %s", ws, type(exc).__name__)
        ok = False
    if not ok:
        raise _err("RAGFLOW_UNAVAILABLE")
    with _tx(bind, identity) as conn:
        _require_owner(conn, identity)
        deleted = sd.delete_workspace_dataset(conn, workspace_id=ws, dataset_id=row["dataset_id"])
        _audit(
            conn,
            identity,
            VERB_DELETED,
            row["dataset_id"],
            f"{VERB_DELETED}:{row['dataset_id']}",
            annotations_deleted=deleted,
        )
    return {"dataset_id": row["dataset_id"], "deleted": True, "annotations_deleted": deleted}
