"""Tenant-scoped reusable prompt templates for the assistant.

Personal keys see only their own templates. Team keys see team templates after
the normal request-time membership exchange; creators or team owners manage a
team template. The selected template is looked up using the authenticated
identity and never by a caller-supplied tenant.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from extensions.auth.apikey import Identity

from .errors import MemoryError, MemoryErrorCode

SCHEMA = "agents_memory"
MAX_NAME = 100
MAX_PROMPT = 16_000


def _scope(identity: Identity) -> tuple[str, str, str | None]:
    if identity.tenant == identity.user:
        return identity.tenant, "personal", None
    return identity.tenant, "team", identity.tenant


def _validate(name: str | None, prompt: str | None) -> tuple[str, str]:
    clean_name = name.strip() if isinstance(name, str) else ""
    clean_prompt = prompt.strip() if isinstance(prompt, str) else ""
    if not clean_name or len(clean_name) > MAX_NAME:
        raise MemoryError(
            f"name must contain 1 to {MAX_NAME} characters",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "name"},
        )
    if not clean_prompt or len(clean_prompt) > MAX_PROMPT:
        raise MemoryError(
            f"prompt must contain 1 to {MAX_PROMPT} characters",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "prompt"},
        )
    return clean_name, clean_prompt


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise MemoryError(
            "template_id must be a UUID",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "template_id"},
        ) from exc


def _row(row) -> dict[str, Any]:
    return {
        "template_id": str(row.id),
        "name": row.name,
        "prompt": row.prompt,
        "scope": row.scope,
        "created_by": row.owner_user_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_templates(conn: sa.Connection, identity: Identity) -> dict[str, Any]:
    tenant, scope, _ = _scope(identity)
    owner_filter = "AND owner_user_id = :owner" if scope == "personal" else ""
    rows = conn.execute(
        text(
            f"""SELECT id, tenant, owner_user_id, scope, name, prompt, created_at, updated_at
                FROM {SCHEMA}.prompt_templates
                WHERE tenant = :tenant AND scope = :scope {owner_filter}
                ORDER BY updated_at DESC, name, id"""
        ),
        {"tenant": tenant, "scope": scope, "owner": identity.user},
    ).all()
    return {"templates": [_row(row) for row in rows]}


def get_template(conn: sa.Connection, identity: Identity, template_id: str) -> dict[str, Any]:
    template_id = _uuid(template_id)
    tenant, scope, _ = _scope(identity)
    owner_filter = "AND owner_user_id = :owner" if scope == "personal" else ""
    row = conn.execute(
        text(
            f"""SELECT id, tenant, owner_user_id, scope, name, prompt, created_at, updated_at
                FROM {SCHEMA}.prompt_templates
                WHERE id = :id AND tenant = :tenant AND scope = :scope {owner_filter}
                LIMIT 1"""
        ),
        {"id": template_id, "tenant": tenant, "scope": scope, "owner": identity.user},
    ).first()
    if row is None:
        raise MemoryError("prompt template not found", code=MemoryErrorCode.NOT_FOUND)
    return _row(row)


def create_template(
    conn: sa.Connection, identity: Identity, name: str, prompt: str
) -> dict[str, Any]:
    name, prompt = _validate(name, prompt)
    tenant, scope, team_tenant = _scope(identity)
    template_id = str(uuid.uuid4())
    try:
        row = conn.execute(
            text(
                f"""INSERT INTO {SCHEMA}.prompt_templates
                    (id, tenant, owner_user_id, scope, team_tenant, name, prompt)
                    VALUES (:id, :tenant, :owner, :scope, :team, :name, :prompt)
                    RETURNING id, tenant, owner_user_id, scope, name, prompt, created_at, updated_at"""
            ),
            {
                "id": template_id,
                "tenant": tenant,
                "owner": identity.user,
                "scope": scope,
                "team": team_tenant,
                "name": name,
                "prompt": prompt,
            },
        ).one()
    except IntegrityError as exc:
        raise MemoryError(
            "a prompt template with this name already exists in this scope",
            code=MemoryErrorCode.CONFLICT,
        ) from exc
    return _row(row)


def _editable(conn: sa.Connection, identity: Identity, template_id: str):
    tenant, scope, _ = _scope(identity)
    row = conn.execute(
        text(
            f"""SELECT id, tenant, owner_user_id, scope, name, prompt, created_at, updated_at
                FROM {SCHEMA}.prompt_templates
                WHERE id = :id AND tenant = :tenant AND scope = :scope
                LIMIT 1 FOR UPDATE"""
        ),
        {"id": _uuid(template_id), "tenant": tenant, "scope": scope},
    ).first()
    if row is None:
        raise MemoryError("prompt template not found", code=MemoryErrorCode.NOT_FOUND)
    if row.owner_user_id != identity.user:
        owner = conn.execute(
            text(
                f"""SELECT 1 FROM {SCHEMA}.memberships
                    WHERE tenant = :tenant AND user_id = :user AND role = 'owner'"""
            ),
            {"tenant": tenant, "user": identity.user},
        ).first()
        if owner is None:
            raise MemoryError("prompt template not found", code=MemoryErrorCode.NOT_FOUND)
    return row


def update_template(
    conn: sa.Connection,
    identity: Identity,
    template_id: str,
    *,
    name: str,
    prompt: str,
) -> dict[str, Any]:
    name, prompt = _validate(name, prompt)
    row = _editable(conn, identity, template_id)
    try:
        updated = conn.execute(
            text(
                f"""UPDATE {SCHEMA}.prompt_templates
                    SET name = :name, prompt = :prompt
                    WHERE id = :id
                    RETURNING id, tenant, owner_user_id, scope, name, prompt, created_at, updated_at"""
            ),
            {"id": row.id, "name": name, "prompt": prompt},
        ).one()
    except IntegrityError as exc:
        raise MemoryError(
            "a prompt template with this name already exists in this scope",
            code=MemoryErrorCode.CONFLICT,
        ) from exc
    return _row(updated)


def delete_template(conn: sa.Connection, identity: Identity, template_id: str) -> dict[str, Any]:
    row = _editable(conn, identity, template_id)
    conn.execute(text(f"DELETE FROM {SCHEMA}.prompt_templates WHERE id = :id"), {"id": row.id})
    return {"template_id": str(row.id), "deleted": True}
