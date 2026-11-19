"""Workspace-to-RAGFlow dataset bindings (``agents_memory.scope_datasets``, 0012).

Connection-level SQL only. A binding row never changes once written: the first
writer wins on either unique key, so a dataset id already bound to another
scope can never be claimed (a squatted legacy name stays unbound). A binding is
deleted only after its dataset is deleted by an archived team's purge (P3-8).
"""

from __future__ import annotations

import sqlalchemy as sa

from .errors import ValidationError

PURPOSES = ("documents", "memory")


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
