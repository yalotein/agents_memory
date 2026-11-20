"""Claim-content redaction verb."""

from __future__ import annotations

import uuid as _uuid
from typing import Any

from sqlalchemy import text

from .errors import (
    InvestigationNotFound,
    ValidationError,
)
from .repo_models import (
    SCHEMA,
    VERB_REDACT,
    VERB_REDACT_OWNER_OVERRIDE,
    Scope,
)


class _Redact:
    """Claim-content redaction."""

    def redact_claim_content(
        self,
        scope: Scope,
        *,
        provenance_id: str,
    ) -> dict[str, Any]:
        """Redact the stored quote behind one provenance row (PII removal).

        Sets ``redacted = true, content = NULL`` on the ``claim_content`` row
        this provenance row points at — the same contract forget documents for
        general memory. The structural citation (claim -> source link, locator,
        stance) stays, so the audit trail retains that a citation existed
        without the raw text. Every read path (``provenance_for``, recall's
        ``why``) already suppresses the quote once the flag is set.

        Scoped like every investigation verb: by default the provenance row
        must belong to the caller's ``(tenant, user_id, investigation_id)`` —
        otherwise this collapses to :class:`InvestigationNotFound`, so a
        cross-user attempt learns nothing about the row's existence. Under a
        shared (team) scope a missed author lookup escalates exactly once:
        the caller's role is re-read from ``memberships`` ON THE SAME
        TRANSACTION (design §4.6 — resolve-time data is never trusted), and
        ``role = 'owner'`` proceeds against the tenant-scoped row, auditing
        under :data:`VERB_REDACT_OWNER_OVERRIDE` with ``actor_sub`` taken from
        the scope; any other role collapses to NOT_FOUND like any miss.
        Personal scopes never consult ``memberships``.

        Idempotent: re-redacting an already-redacted quote is a no-op success
        that appends no second event. A provenance row with no quote at all is
        NOT_FOUND (nothing to redact).

        Returns ``{provenance_id, content_id, redacted, event_id,
        owner_override, deleted, already_deleted}`` (``deleted`` when this
        call redacted it) — ``event_id`` is the id of the event whose
        projection wrote the claim into the semantic index, i.e. what the
        index purge seam ``RagflowIndex.delete_memory(tenant, event_id)``
        needs (``None`` when the row carries no event id); purging the index
        itself is the caller's job.
        """
        if not provenance_id or not str(provenance_id).strip():
            raise ValidationError(
                "provenance_id must be non-empty",
                details={"field": "provenance_id"},
            )
        try:
            pid = _uuid.UUID(str(provenance_id))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError(
                "provenance_id must be a valid UUID",
                details={"field": "provenance_id"},
            ) from exc

        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT p.id, p.claim, p.event_id, p.content_id, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE p.id = :provenance_id
                      AND p.tenant = :tenant AND p.user_id = :user_id
                      AND p.investigation_id = :investigation_id
                    """
                ),
                {**scope.as_params(), "provenance_id": str(pid)},
            ).first()
            owner_override = False
            if row is None and scope.shared and self._caller_role(conn, scope) == "owner":
                # Owner override (design §4.6): the role is fetched on this
                # same connection/transaction, never from resolve-time data;
                # only 'owner' proceeds with the tenant-scoped re-lookup.
                row = conn.execute(
                    text(
                        f"""
                            SELECT p.id, p.claim, p.event_id, p.content_id,
                                   c.redacted
                            FROM {SCHEMA}.claim_provenance p
                            LEFT JOIN {SCHEMA}.claim_content c
                                ON c.id = p.content_id
                            WHERE p.id = :provenance_id
                              AND p.tenant = :tenant
                              AND p.investigation_id = :investigation_id
                            """
                    ),
                    {
                        "provenance_id": str(pid),
                        "tenant": scope.tenant,
                        "investigation_id": scope.event_group_id(),
                    },
                ).first()
                owner_override = row is not None
            if row is None:
                raise InvestigationNotFound(
                    "provenance not found in scope",
                    details={"provenance_id": str(pid)},
                )
            content_id = row.content_id
            if content_id is None:
                raise InvestigationNotFound(
                    "provenance has no quote to redact",
                    details={"provenance_id": str(pid), "reason": "no_quote"},
                )
            event_id = str(row.event_id) if row.event_id is not None else None
            if bool(row.redacted):
                # Replay-safe: already redacted -> no-op success, no new event.
                return {
                    "provenance_id": str(pid),
                    "content_id": str(content_id),
                    "redacted": True,
                    "event_id": event_id,
                    "owner_override": owner_override,
                    "deleted": False,
                    "already_deleted": True,
                }

            # Structure-only payload: never the quote text itself.
            payload: dict[str, Any] = {
                "provenance_id": str(pid),
                "content_id": str(content_id),
                "claim": row.claim,
            }
            if owner_override:
                payload["actor_sub"] = scope.user_id
            self._append_event(
                conn,
                scope,
                VERB_REDACT_OWNER_OVERRIDE if owner_override else VERB_REDACT,
                payload,
                None,
            )

            conn.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.claim_content
                    SET redacted = true, content = NULL
                    WHERE id = :content_id
                    """
                ),
                {"content_id": str(content_id)},
            )

        return {
            "provenance_id": str(pid),
            "content_id": str(content_id),
            "redacted": True,
            "event_id": event_id,
            "owner_override": owner_override,
            "deleted": True,
            "already_deleted": False,
        }
