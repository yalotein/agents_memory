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

from agents_memory.auth.apikey import Identity

from .errors import MemoryError, MemoryErrorCode
from .retention import _append_audit

SCHEMA = "agents_memory"
VERB_TEMPLATE_DELETED = "prompt_template_deleted"
VERB_TEMPLATE_DELETED_OWNER_OVERRIDE = "prompt_template_deleted_owner_override"
VERB_TEMPLATE_UPDATED_OWNER_OVERRIDE = "prompt_template_updated_owner_override"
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
                    WHERE tenant = :tenant AND user_id = :user AND role = 'owner'
                    FOR SHARE"""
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
    name: str | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    """Change the name, the prompt or both; a field left out keeps its value (MIFC-12)."""
    if name is None and prompt is None:
        raise MemoryError(
            "give name, prompt or both",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "name", "reason": "name_or_prompt_required"},
        )
    row = _editable(conn, identity, template_id)
    name, prompt = _validate(
        row.name if name is None else name, row.prompt if prompt is None else prompt
    )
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
    if row.owner_user_id != identity.user:
        _audit(conn, identity, row, VERB_TEMPLATE_UPDATED_OWNER_OVERRIDE, None)
    return _row(updated)


def _audit(conn: sa.Connection, identity: Identity, row, verb: str, key: str | None) -> None:
    _append_audit(
        conn,
        tenant=row.tenant,
        user_id=identity.user,
        investigation_id=str(row.id),
        verb=verb,
        payload={
            "template_id": str(row.id),
            "scope": row.scope,
            "owner_user_id": row.owner_user_id,
        },
        idempotency_key=key,
    )


def delete_template(conn: sa.Connection, identity: Identity, template_id: str) -> dict[str, Any]:
    """Delete by the author or a team owner (audited); a repeat is ``already_deleted``.

    An already-deleted personal template is visible only to its owner; a team
    template to any member of the team.
    """
    template_id = _uuid(template_id)
    key = f"prompt_template_delete:{template_id}"
    try:
        row = _editable(conn, identity, template_id)
    except MemoryError as exc:
        if exc.code is not MemoryErrorCode.NOT_FOUND:
            raise
        tenant, scope, _ = _scope(identity)
        audit = conn.execute(
            text(
                f"""SELECT payload FROM {SCHEMA}.investigation_events
                    WHERE tenant = :tenant AND idempotency_key = :key LIMIT 1"""
            ),
            {"tenant": tenant, "key": key},
        ).scalar()
        if (
            not audit
            or audit.get("scope") != scope
            or (scope == "personal" and audit.get("owner_user_id") != identity.user)
        ):
            raise
        return {
            "template_id": template_id,
            "deleted": False,
            "already_deleted": True,
            "owner_override": False,
        }
    conn.execute(text(f"DELETE FROM {SCHEMA}.prompt_templates WHERE id = :id"), {"id": row.id})
    owner_override = row.owner_user_id != identity.user
    _audit(
        conn,
        identity,
        row,
        VERB_TEMPLATE_DELETED_OWNER_OVERRIDE if owner_override else VERB_TEMPLATE_DELETED,
        key,
    )
    return {
        "template_id": template_id,
        "deleted": True,
        "already_deleted": False,
        "owner_override": owner_override,
    }
