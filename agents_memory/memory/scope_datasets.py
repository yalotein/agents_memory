"""Workspace-to-RAGFlow dataset bindings (``agents_memory.scope_datasets``, 0012, 0017).

Connection-level SQL only. A binding row never changes once written: the first
writer wins on either unique key, so a dataset id already bound to another
scope can never be claimed (a squatted legacy name stays unbound). A binding is
deleted only after its dataset is deleted by an archived team's purge (P3-8).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa

from .errors import MemoryError, MemoryErrorCode, ValidationError

PURPOSES = ("documents", "memory")
# Named document datasets (0017): ('<ws>::ds::<key>', 'documents'); the migration CHECK pins the shape.
DATASET_KEY_RE = re.compile(r"^[0-9a-f]{12}$")
_ROW_COLS = "workspace_id, scope_id, dataset_id, name, is_default, created_by, created_at"
_SD = "agents_memory.scope_datasets"


def _check(scope_id: str, purpose: str, dataset_id: str | None = None) -> None:
    if not scope_id or len(scope_id) > 300:
        raise ValidationError("scope_id must be 1-300 characters")
    if purpose not in PURPOSES:
        raise ValidationError(f"purpose must be one of {', '.join(PURPOSES)}")
    if dataset_id is not None and (not dataset_id or len(dataset_id) > 256):
        raise ValidationError("dataset_id must be 1-256 characters")


def bound_dataset_id(conn: sa.Connection, scope_id: str, purpose: str = "documents") -> str | None:
    """Return the dataset id bound to ``(scope_id, purpose)``, or ``None``."""
    _check(scope_id, purpose)
    return conn.execute(
        sa.text(
            "SELECT dataset_id FROM agents_memory.scope_datasets"
            " WHERE scope_id = :s AND purpose = :p"
        ),
        {"s": scope_id, "p": purpose},
    ).scalar_one_or_none()


def bind_dataset(
    conn: sa.Connection, scope_id: str, dataset_id: str, purpose: str = "documents"
) -> None:
    """Bind ``dataset_id`` to ``(scope_id, purpose)``; a conflict on either key is a no-op."""
    _check(scope_id, purpose, dataset_id)
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id)"
            " VALUES (:s, :p, :d) ON CONFLICT DO NOTHING"
        ),
        {"s": scope_id, "p": purpose, "d": dataset_id},
    )


def bound_datasets(conn: sa.Connection, scope_id: str) -> dict[str, str]:
    """Every binding of ``scope_id`` as ``{purpose: dataset_id}``, in purpose order."""
    rows = conn.execute(
        sa.text(
            "SELECT purpose, dataset_id FROM agents_memory.scope_datasets"
            " WHERE scope_id = :s ORDER BY purpose"
        ),
        {"s": scope_id},
    ).all()
    return {r.purpose: r.dataset_id for r in rows}


def unbind_dataset(conn: sa.Connection, scope_id: str, purpose: str) -> None:
    """Drop the ``(scope_id, purpose)`` binding; only a purge of a deleted dataset calls this."""
    _check(scope_id, purpose)
    conn.execute(
        sa.text("DELETE FROM agents_memory.scope_datasets WHERE scope_id = :s AND purpose = :p"),
        {"s": scope_id, "p": purpose},
    )


def named_scope_id(workspace_id: str, key: str) -> str:
    """The ``scope_id`` of a named documents dataset of ``workspace_id``."""
    if not workspace_id or "::" in workspace_id:
        raise ValidationError("workspace_id is required")
    if not isinstance(key, str) or not DATASET_KEY_RE.match(key):
        raise ValidationError("dataset key must be 12 lowercase hex characters")
    return f"{workspace_id}::ds::{key}"


def _row(row: Any) -> dict[str, Any]:
    return dict(row._mapping)


def list_workspace_datasets(conn: sa.Connection, workspace_ids: Sequence[str]) -> list[dict]:
    """Every documents dataset of ``workspace_ids``: per workspace the default first, then by name."""
    rows = conn.execute(
        sa.text(
            f"SELECT {_ROW_COLS} FROM {_SD} WHERE purpose = 'documents' AND workspace_id = ANY(:ws)"
            " ORDER BY workspace_id, is_default DESC, lower(name), created_at"
        ),
        {"ws": list(workspace_ids)},
    ).all()
    return [_row(r) for r in rows]


def get_workspace_dataset(conn: sa.Connection, workspace_id: str, dataset_id: str) -> dict | None:
    """The documents dataset ``dataset_id`` of ``workspace_id``, or ``None``."""
    row = conn.execute(
        sa.text(
            f"SELECT {_ROW_COLS} FROM {_SD}"
            " WHERE purpose = 'documents' AND workspace_id = :ws AND dataset_id = :d"
        ),
        {"ws": workspace_id, "d": dataset_id},
    ).first()
    return _row(row) if row is not None else None


def count_workspace_datasets(conn: sa.Connection, workspace_id: str) -> int:
    """Documents datasets of ``workspace_id``, the default included."""
    return conn.execute(
        sa.text(f"SELECT count(*) FROM {_SD} WHERE purpose = 'documents' AND workspace_id = :ws"),
        {"ws": workspace_id},
    ).scalar_one()


def insert_workspace_dataset(
    conn: sa.Connection, *, workspace_id: str, key: str, dataset_id: str, name: str, created_by: str
) -> bool:
    """Insert a named dataset; ``False`` when its key, ``dataset_id`` or name is taken."""
    scope_id = named_scope_id(workspace_id, key)
    _check(scope_id, "documents", dataset_id)
    result = conn.execute(
        sa.text(
            f"INSERT INTO {_SD} (scope_id, purpose, dataset_id, name, created_by)"
            " VALUES (:s, 'documents', :d, :n, :c) ON CONFLICT DO NOTHING"
        ),
        {"s": scope_id, "d": dataset_id, "n": name, "c": created_by},
    )
    return result.rowcount == 1


def _not_found() -> MemoryError:
    return MemoryError(code=MemoryErrorCode.NOT_FOUND, details={"object": "dataset"})


def rename_workspace_dataset(
    conn: sa.Connection, *, workspace_id: str, dataset_id: str, name: str
) -> dict:
    """Rename a documents dataset (the default too); a name clash is ``CONFLICT``."""
    try:
        with conn.begin_nested():
            row = conn.execute(
                sa.text(
                    f"UPDATE {_SD} SET name = :n WHERE purpose = 'documents'"
                    f" AND workspace_id = :ws AND dataset_id = :d RETURNING {_ROW_COLS}"
                ),
                {"n": name, "ws": workspace_id, "d": dataset_id},
            ).first()
    except sa.exc.IntegrityError as exc:
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            != "scope_datasets_name_uidx"
        ):
            raise
        holder = conn.execute(
            sa.text(
                f"SELECT dataset_id FROM {_SD} WHERE workspace_id = :ws AND lower(name) = lower(:n)"
            ),
            {"ws": workspace_id, "n": name},
        ).scalar_one_or_none()
        raise MemoryError(code=MemoryErrorCode.CONFLICT, details={"dataset_id": holder}) from None
    if row is None:
        raise _not_found()
    return _row(row)


def delete_workspace_dataset(conn: sa.Connection, *, workspace_id: str, dataset_id: str) -> int:
    """Delete a named dataset row and its annotations; returns the annotations deleted."""
    row = conn.execute(
        sa.text(
            f"SELECT is_default FROM {_SD} WHERE purpose = 'documents'"
            " AND workspace_id = :ws AND dataset_id = :d FOR UPDATE"
        ),
        {"ws": workspace_id, "d": dataset_id},
    ).first()
    if row is None:
        raise _not_found()
    if row.is_default:
        raise MemoryError(code=MemoryErrorCode.CONFLICT, details={"reason": "default_dataset"})
    deleted = conn.execute(
        sa.text(
            "DELETE FROM agents_memory.document_annotations WHERE tenant = :ws AND dataset_id = :d"
        ),
        {"ws": workspace_id, "d": dataset_id},
    ).rowcount
    conn.execute(
        sa.text(f"DELETE FROM {_SD} WHERE workspace_id = :ws AND dataset_id = :d"),
        {"ws": workspace_id, "d": dataset_id},
    )
    return deleted
