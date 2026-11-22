"""Live-gate cleanup of workspace dataset bindings (``agents_memory.scope_datasets``, 0012).

Datasets are found by the bound id, never by name: a name can be renamed or
squatted, an id cannot. Both purposes (``documents`` and the hidden ``memory``
dataset) are covered because both are rows of the same table.
"""

from __future__ import annotations

import os

import httpx
import sqlalchemy as sa


def _rf() -> tuple[str, str]:
    base = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
    return base, os.environ.get("RAGFLOW_API_KEY", "")


def bound_dataset_ids(conn: sa.Connection, scope_ids: list[str]) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            sa.text(
                "SELECT dataset_id FROM agents_memory.scope_datasets WHERE scope_id = ANY(:ids)"
            ),
            {"ids": scope_ids},
        )
    ]


def drop_scope_datasets(conn: sa.Connection, scope_ids: list[str]) -> list[str]:
    """Delete every dataset bound to ``scope_ids`` by id, then the binding rows.

    Runs inside the caller's transaction, before the teams delete. RAGFlow is
    best effort (a transport error never aborts the Postgres cleanup); the
    returned ids let the residue report confirm the datasets are gone.
    """
    ids = bound_dataset_ids(conn, scope_ids)
    base, key = _rf()
    for ds in ids if key else []:
        try:
            httpx.request(
                "DELETE",
                f"{base}/api/v1/datasets",
                headers={"Authorization": f"Bearer {key}"},
                json={"ids": [ds]},
                timeout=30,
            )
        except httpx.HTTPError:
            pass  # reported by scope_dataset_residue as a dataset left
    conn.execute(
        sa.text("DELETE FROM agents_memory.scope_datasets WHERE scope_id = ANY(:ids)"),
        {"ids": scope_ids},
    )
    return ids


def scope_dataset_residue(
    conn: sa.Connection, scope_ids: list[str], dataset_ids: list[str]
) -> dict:
    """``scope_datasets`` rows left for ``scope_ids`` and bound datasets that still exist."""
    rows = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.scope_datasets WHERE scope_id = ANY(:ids)"),
        {"ids": scope_ids},
    ).scalar_one()
    base, key = _rf()
    alive = 0
    for ds in dataset_ids if key else []:
        try:
            body = httpx.get(
                f"{base}/api/v1/datasets",
                headers={"Authorization": f"Bearer {key}"},
                params={"id": ds},
                timeout=30,
            ).json()
        except (httpx.HTTPError, ValueError):
            alive += 1  # unknown counts as left: residue never passes on a guess
            continue
        alive += int(body.get("code") == 0 and bool(body.get("data")))
    return {"scope_datasets": rows, "bound_datasets_left": alive}
