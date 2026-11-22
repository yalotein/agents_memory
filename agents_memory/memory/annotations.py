"""Tenant-scoped persistent document annotations; Postgres is their only owner.

Create takes a dataset id the MCP server has verified against RAGFlow; each row
keeps it as information only. List and delete are scoped by tenant alone, so
they work while RAGFlow is down and survive a dataset rebind. Team annotations
are visible to every current team member; private annotations remain author-only.
Team owners may delete team-visible annotations; deletes are audited in the ledger.
"""

from __future__ import annotations

import json
import math
import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from agents_memory.auth.apikey import Identity

from .errors import MemoryError, MemoryErrorCode
from .retention import _append_audit

SCHEMA = "agents_memory"
VERB_ANNOTATION_DELETED = "annotation_deleted"
VERB_ANNOTATION_DELETED_OWNER_OVERRIDE = "annotation_deleted_owner_override"
MAX_QUOTE = 8_000
MAX_BODY = 8_000
MAX_LOCATOR_BYTES = 16_384
MAX_DOCUMENT_ID = 256
VISIBILITIES = ("private", "team")
# Mirrors delete_annotation's rule (author, or a team owner on a team row); alias a, bind :me.
CAN_DELETE_SQL = f"""(a.author_user_id = :me
     OR (a.visibility = 'team' AND EXISTS (
           SELECT 1 FROM {SCHEMA}.memberships m
           WHERE m.tenant = a.tenant AND m.user_id = :me AND m.role = 'owner')))"""


def _required_text(value: str | None, field: str, limit: int) -> str:
    clean = value.strip() if isinstance(value, str) else ""
    if not clean or len(clean) > limit:
        raise MemoryError(
            f"{field} must contain 1 to {limit} characters",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    return clean


def _validate_locator(locator: dict[str, Any] | None) -> dict[str, Any]:
    """Validate page, extracted-text, and normalized-rectangle anchors.

    The quote is authoritative. Text offsets are zero-based, half-open hints into
    the text as the viewer renders it (UTF-16 code units, as the browser counts
    them). PDF notes store a one-based ``page`` and ``rects`` normalized to the
    page dimensions only.
    """
    if locator is None:
        return {}
    if not isinstance(locator, dict):
        raise MemoryError(
            "locator must be a JSON object",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator"},
        )
    allowed = {"page", "start_offset", "end_offset", "rects"}
    if set(locator) - allowed:
        raise MemoryError(
            "locator supports only page, start_offset, end_offset, and rects",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator", "allowed": sorted(allowed)},
        )

    page = locator.get("page")
    if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
        raise MemoryError(
            "locator.page must be a 1-based positive integer",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator.page"},
        )
    start = locator.get("start_offset")
    end = locator.get("end_offset")
    if (start is None) != (end is None):
        raise MemoryError(
            "locator.start_offset and locator.end_offset must be supplied together",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator"},
        )
    if start is not None and (
        not isinstance(start, int)
        or isinstance(start, bool)
        or not isinstance(end, int)
        or isinstance(end, bool)
        or start < 0
        or end <= start
    ):
        raise MemoryError(
            "locator offsets must be non-negative integers with end_offset > start_offset",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator"},
        )

    rects = locator.get("rects")
    if rects is not None:
        if not isinstance(rects, list) or not rects or len(rects) > 50 or page is None:
            raise MemoryError(
                "locator.rects must be a non-empty list of at most 50 rectangles with page",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": "locator.rects"},
            )
        for rect in rects:
            if not isinstance(rect, dict) or set(rect) != {"x", "y", "width", "height"}:
                raise MemoryError(
                    "each locator rectangle must contain x, y, width, and height",
                    code=MemoryErrorCode.VALIDATION_ERROR,
                    details={"field": "locator.rects"},
                )
            coords = [rect[k] for k in ("x", "y", "width", "height")]
            if any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                for value in coords
            ):
                raise MemoryError(
                    "rectangle coordinates must be finite numbers",
                    code=MemoryErrorCode.VALIDATION_ERROR,
                    details={"field": "locator.rects"},
                )
            x, y, width, height = (float(value) for value in coords)
            if (
                x < 0
                or y < 0
                or width <= 0
                or height <= 0
                or x + width > 1.000001
                or y + height > 1.000001
            ):
                raise MemoryError(
                    "rectangle coordinates must be normalized to the page (0..1)",
                    code=MemoryErrorCode.VALIDATION_ERROR,
                    details={"field": "locator.rects"},
                )
    return locator


def _validate(
    identity: Identity,
    document_id: str | None,
    quote: str | None,
    body: str | None,
    locator: dict[str, Any] | None,
    visibility: str | None,
) -> tuple[str, str | None, str, dict[str, Any], str]:
    doc = _required_text(document_id, "document_id", MAX_DOCUMENT_ID)
    raw_quote = quote if isinstance(quote, str) else ""
    clean_quote = raw_quote if raw_quote.strip() else ""
    clean_body = body.strip() if isinstance(body, str) else ""
    if len(clean_quote) > MAX_QUOTE:
        raise MemoryError(
            f"quote must be at most {MAX_QUOTE} characters",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "quote"},
        )
    if len(clean_body) > MAX_BODY:
        raise MemoryError(
            f"body must be at most {MAX_BODY} characters",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "body"},
        )
    if not clean_quote and not clean_body:
        raise MemoryError(
            "provide a selected quote, an annotation body, or both",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "quote"},
        )
    normalized_locator = _validate_locator(locator)
    if (
        len(json.dumps(normalized_locator, ensure_ascii=False, default=str).encode("utf-8"))
        > MAX_LOCATOR_BYTES
    ):
        raise MemoryError(
            f"locator must be at most {MAX_LOCATOR_BYTES} bytes",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "locator"},
        )

    requested_visibility = visibility or ("team" if identity.tenant != identity.user else "private")
    if requested_visibility not in VISIBILITIES:
        raise MemoryError(
            "visibility must be 'private' or 'team'",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "visibility", "allowed": list(VISIBILITIES)},
        )
    if identity.tenant == identity.user and requested_visibility != "private":
        raise MemoryError(
            "personal workspace annotations are private",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "visibility", "allowed": ["private"]},
        )
    return doc, clean_quote or None, clean_body, normalized_locator, requested_visibility


def create_annotation(
    conn: sa.Connection,
    identity: Identity,
    *,
    dataset_id: str,
    document_id: str,
    quote: str | None = None,
    body: str | None = None,
    locator: dict[str, Any] | None = None,
    visibility: str | None = None,
) -> dict[str, Any]:
    """Create a comment/highlight; default visibility follows workspace kind."""
    dataset = _required_text(dataset_id, "dataset_id", 256)
    doc, clean_quote, clean_body, normalized_locator, resolved_visibility = _validate(
        identity, document_id, quote, body, locator, visibility
    )
    annotation_id = str(uuid.uuid4())
    row = conn.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.document_annotations (
                annotation_id, tenant, author_user_id, dataset_id, document_id,
                quote, body, locator, visibility
            ) VALUES (
                :annotation_id, :tenant, :author_user_id, :dataset_id, :document_id,
                :quote, :body, CAST(:locator AS jsonb), :visibility
            )
            RETURNING created_at, updated_at
            """
        ),
        {
            "annotation_id": annotation_id,
            "tenant": identity.tenant,
            "author_user_id": identity.user,
            "dataset_id": dataset,
            "document_id": doc,
            "quote": clean_quote,
            "body": clean_body,
            "locator": json.dumps(normalized_locator, ensure_ascii=False),
            "visibility": resolved_visibility,
        },
    ).one()
    return {
        "annotation_id": annotation_id,
        "tenant": identity.tenant,
        "author_user_id": identity.user,
        "dataset_id": dataset,
        "document_id": doc,
        "quote": clean_quote,
        "body": clean_body,
        "locator": normalized_locator,
        "visibility": resolved_visibility,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_annotations(
    conn: sa.Connection,
    identity: Identity,
    *,
    document_id: str | None = None,
    dataset_id: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List team-visible and caller-authored private annotations in this tenant.

    ``document_id`` narrows to one document and ``dataset_id`` to one dataset; without
    them every visible row is listed.
    """
    doc = (
        None if document_id is None else _required_text(document_id, "document_id", MAX_DOCUMENT_ID)
    )
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise MemoryError(
            "limit must be between 1 and 500",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "limit"},
        )
    rows = conn.execute(
        text(
            f"""
            SELECT a.annotation_id, a.author_user_id, a.dataset_id, a.document_id,
                   a.quote, a.body, a.locator, a.visibility, a.created_at, a.updated_at,
                   (a.author_user_id = :me) AS mine, {CAN_DELETE_SQL} AS can_delete
            FROM {SCHEMA}.document_annotations a
            WHERE a.tenant = :tenant
              AND (CAST(:document_id AS text) IS NULL OR a.document_id = :document_id)
              AND (CAST(:dataset_id AS text) IS NULL OR a.dataset_id = :dataset_id)
              AND (a.visibility = 'team' OR a.author_user_id = :me)
            ORDER BY a.created_at DESC, a.annotation_id
            LIMIT :limit
            """
        ),
        {
            "tenant": identity.tenant,
            "me": identity.user,
            "document_id": doc,
            "dataset_id": dataset_id,
            "limit": limit,
        },
    ).all()
    return {
        "document_id": doc,
        "annotations": [
            {
                "annotation_id": str(row.annotation_id),
                "author_user_id": row.author_user_id,
                "dataset_id": row.dataset_id,
                "document_id": row.document_id,
                "quote": row.quote,
                "body": row.body,
                "locator": row.locator
                if isinstance(row.locator, dict)
                else json.loads(row.locator or "{}"),
                "visibility": row.visibility,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "mine": bool(row.mine),
                "can_delete": bool(row.can_delete),
            }
            for row in rows
        ],
    }


def delete_annotation(
    conn: sa.Connection,
    identity: Identity,
    *,
    annotation_id: str,
) -> dict[str, Any]:
    """Delete an annotation: its author, or a team owner for a team-visible row.

    The owner role is re-read on this transaction. Every delete is audited in
    the ledger, so a repeat by anyone who could see the row is
    ``already_deleted``; anyone else gets NOT_FOUND.
    """
    try:
        parsed_id = str(uuid.UUID(str(annotation_id)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise MemoryError(
            "annotation_id must be a UUID",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "annotation_id"},
        ) from exc
    key = f"annotation_delete:{parsed_id}"
    row = conn.execute(
        text(
            f"""
            SELECT annotation_id, author_user_id, document_id, visibility
            FROM {SCHEMA}.document_annotations
            WHERE annotation_id = :annotation_id AND tenant = :tenant
            FOR UPDATE
            """
        ),
        {"annotation_id": parsed_id, "tenant": identity.tenant},
    ).first()
    if row is None:
        audit = conn.execute(
            text(
                f"""
                SELECT payload FROM {SCHEMA}.investigation_events
                WHERE tenant = :tenant AND idempotency_key = :key
                LIMIT 1
                """
            ),
            {"tenant": identity.tenant, "key": key},
        ).scalar()
        if audit and (
            audit.get("visibility") == "team" or audit.get("author_user_id") == identity.user
        ):
            return {
                "annotation_id": parsed_id,
                "deleted": False,
                "already_deleted": True,
                "owner_override": False,
            }
        raise MemoryError("annotation not found", code=MemoryErrorCode.NOT_FOUND)
    owner_override = row.author_user_id != identity.user
    if owner_override and (row.visibility != "team" or _caller_role(conn, identity) != "owner"):
        raise MemoryError("annotation not found", code=MemoryErrorCode.NOT_FOUND)
    conn.execute(
        text(f"DELETE FROM {SCHEMA}.document_annotations WHERE annotation_id = :annotation_id"),
        {"annotation_id": parsed_id},
    )
    _append_audit(
        conn,
        tenant=identity.tenant,
        user_id=identity.user,
        investigation_id=parsed_id,
        verb=VERB_ANNOTATION_DELETED_OWNER_OVERRIDE if owner_override else VERB_ANNOTATION_DELETED,
        payload={
            "annotation_id": parsed_id,
            "document_id": row.document_id,
            "author_user_id": row.author_user_id,
            "visibility": row.visibility,
        },
        idempotency_key=key,
    )
    return {
        "annotation_id": parsed_id,
        "deleted": True,
        "already_deleted": False,
        "owner_override": owner_override,
    }


def _caller_role(conn: sa.Connection, identity: Identity) -> str | None:
    """The caller's team role, re-read and share-locked on this transaction."""
    return conn.execute(
        text(
            f"""
            SELECT role FROM {SCHEMA}.memberships
            WHERE tenant = :tenant AND user_id = :user_id
            FOR SHARE
            """
        ),
        {"tenant": identity.tenant, "user_id": identity.user},
    ).scalar()


__all__ = [
    "CAN_DELETE_SQL",
    "VERB_ANNOTATION_DELETED",
    "VERB_ANNOTATION_DELETED_OWNER_OVERRIDE",
    "create_annotation",
    "delete_annotation",
    "list_annotations",
]
