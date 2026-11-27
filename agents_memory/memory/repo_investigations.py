"""Investigation write verbs: start, finding, ruled-out and claim provenance."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from .errors import ValidationError
from .recall import FINDING_STATUSES
from .repo_models import (
    SCHEMA,
    VERB_FINDING,
    VERB_PROVENANCE,
    VERB_RULED_OUT,
    VERB_START,
    Scope,
    _json,
    _valid_confidence,
)
from .repo_reads import claim_id


class _Investigations:
    """Investigation write verbs."""

    def start_investigation(
        self,
        scope: Scope,
        *,
        title: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Begin (or no-op re-begin) an investigation. Returns the scope echo.

        Idempotent: calling twice with the same key does not append a second
        ``investigation_started`` event.
        """
        payload = {"title": title} if title else {}
        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            event_id, _created = self._append_event(
                conn, scope, VERB_START, payload, idempotency_key, {"title": title or None}
            )
        return {
            "investigation_id": scope.investigation_id,
            "tenant": scope.tenant,
            "user_id": scope.user_id,
            "event_id": event_id,
            "title": title,
        }

    def record_finding(
        self,
        scope: Scope,
        *,
        summary: str,
        detail: dict[str, Any] | None = None,
        status: str = "open",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Append a finding event and project it into ``findings`` (same txn)."""
        if not summary or not summary.strip():
            raise ValidationError("finding summary must be non-empty")
        # Validate BEFORE anything is written: a typo'd status (e.g. 'decieded')
        # must raise here and never reach the event log / findings projection,
        # where recall would silently mis-file (or drop) the conclusion.
        if status not in FINDING_STATUSES:
            raise ValidationError(
                f"status must be one of {sorted(FINDING_STATUSES)}",
                details={"field": "status"},
            )
        detail = detail or {}
        # Event payload is STRUCTURE only (summary is a short label, not PII body).
        payload = {"summary": summary, "status": status, "has_detail": bool(detail)}
        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            event_id, created = self._append_event(
                conn,
                scope,
                VERB_FINDING,
                payload,
                idempotency_key,
                {"summary": summary, "status": status, "detail": detail},
            )
            if created:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.findings
                            (investigation_id, tenant, user_id, event_id,
                             summary, detail, status)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id,
                             :summary, CAST(:detail_json AS jsonb), :status)
                        ON CONFLICT (event_id) DO NOTHING
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "summary": summary,
                        "detail_json": _json(detail),
                        "status": status,
                    },
                )
                self._enqueue_index(conn, scope, event_id)
        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                summary,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "finding",
                    "status": status,
                },
                user=scope.user_id,
            )
        return {"event_id": event_id, "summary": summary, "status": status}

    def record_ruled_out(
        self,
        scope: Scope,
        *,
        direction: str,
        reason: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Append a ruled-out event and project it into ``ruled_out`` (same txn)."""
        if not direction or not direction.strip():
            raise ValidationError("ruled_out direction must be non-empty")
        payload = {"direction": direction, "has_reason": bool(reason)}
        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            event_id, created = self._append_event(
                conn,
                scope,
                VERB_RULED_OUT,
                payload,
                idempotency_key,
                {"direction": direction, "reason": reason},
            )
            if created:
                conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.ruled_out
                            (investigation_id, tenant, user_id, event_id,
                             direction, reason)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id,
                             :direction, :reason)
                        ON CONFLICT (event_id) DO NOTHING
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "direction": direction,
                        "reason": reason,
                    },
                )
                self._enqueue_index(conn, scope, event_id)
        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                direction,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "ruled_out",
                    "reason": reason,
                },
                user=scope.user_id,
            )
        return {"event_id": event_id, "direction": direction, "reason": reason}

    def record_claim_provenance(
        self,
        scope: Scope,
        *,
        claim: str,
        source_ref: str | None = None,
        source_version: str | None = None,
        source_title: str | None = None,
        source_metadata: dict[str, Any] | None = None,
        locator: dict[str, Any] | None = None,
        patent_claim_no: str | None = None,
        stance: str = "uncertain",
        confidence: float | None = None,
        jurisdiction: str | None = None,
        quote: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Record claim->source provenance.

        The raw ``quote`` (PII) is written ONLY to ``claim_content`` and
        referenced by ``content_id``; it never enters the event payload. If a
        ``source_ref`` is given, a ``sources`` projection row is upserted (by
        scope + ref + version) so the provenance can FK to it — repeated
        citations of the same document share ONE row, and the newest citation's
        ``source_title``/``source_metadata`` refresh it (last write wins). The
        citation's own label (``source_metadata['label']``, a string) is kept
        on its provenance row: recall attaches a source to the finding of that
        label, and the shared row holds only the newest citation's. All in one
        transaction.
        """
        if not claim or not claim.strip():
            raise ValidationError("claim must be non-empty")
        if stance not in ("support", "contradict", "uncertain"):
            raise ValidationError(
                "stance must be support|contradict|uncertain",
                details={"stance": stance},
            )
        # Validate BEFORE anything is written (same contract as `status` on
        # record_finding): an out-of-range confidence must raise here and never
        # reach the event log / projections, where it would silently corrupt
        # every salience ranking that reads it.
        if confidence is not None and not _valid_confidence(confidence):
            raise ValidationError(
                "confidence must be a number in [0, 1]",
                details={"field": "confidence"},
            )
        if source_metadata is not None and not isinstance(source_metadata, dict):
            raise ValidationError(
                "source_metadata must be a mapping",
                details={"field": "source_metadata"},
            )
        locator = locator or {}
        # Payload carries pointers/structure, never the quote text (or the
        # source metadata values — keys only).
        payload = {
            "claim": claim,
            "stance": stance,
            "source_ref": source_ref,
            "has_quote": bool(quote),
            "has_title": bool(source_title),
            "source_metadata_keys": sorted((source_metadata or {}).keys()),
            "locator_keys": sorted(locator.keys()),
        }
        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            event_id, created = self._append_event(
                conn,
                scope,
                VERB_PROVENANCE,
                payload,
                idempotency_key,
                {"claim": claim, "stance": stance, "source_ref": source_ref, "quote": quote},
            )
            result: dict[str, Any] = {
                "event_id": event_id,
                "claim": claim,
                "claim_id": claim_id(claim),
                "stance": stance,
            }
            if not created:
                # Replay: return the existing provenance row id if present.
                existing = conn.execute(
                    text(
                        f"""
                        SELECT id, content_id FROM {SCHEMA}.claim_provenance
                        WHERE event_id = :event_id
                          AND tenant = :tenant AND user_id = :user_id
                          AND investigation_id = :investigation_id
                        """
                    ),
                    {**scope.as_params(), "event_id": event_id},
                ).first()
                if existing is not None:
                    result["provenance_id"] = str(existing[0])
                    result["content_id"] = str(existing[1]) if existing[1] is not None else None
            else:
                # raw quote -> claim_content (the only PII home)
                content_id: str | None = None
                if quote is not None:
                    content_id = conn.execute(
                        text(
                            f"""
                            INSERT INTO {SCHEMA}.claim_content (content, tenant)
                            VALUES (:content, :tenant)
                            RETURNING id
                            """
                        ),
                        {"content": quote, "tenant": scope.tenant},
                    ).scalar_one()
                    content_id = str(content_id)

                # optional sources projection row (FK target for provenance).
                # Upsert by (scope, source_ref, source_version): citation events
                # are per-event rows, but a source is a logical document — N
                # citations of the same ref+version must share ONE row (unique
                # index sources_ref_version_uidx, migration 0004). The newest
                # citation's title/metadata refresh the row (last write wins);
                # the row keeps the FIRST event_id that introduced it.
                source_id: str | None = None
                source_label: str | None = None
                if source_ref:
                    source_id = conn.execute(
                        text(
                            f"""
                            INSERT INTO {SCHEMA}.sources
                                (investigation_id, tenant, user_id, event_id,
                                 source_ref, source_version, title, metadata)
                            VALUES
                                (:investigation_id, :tenant, :user_id, :event_id,
                                 :source_ref, :source_version, :title,
                                 CAST(:metadata_json AS jsonb))
                            ON CONFLICT
                                (tenant, user_id, investigation_id,
                                 source_ref, source_version)
                                DO UPDATE SET
                                    title = EXCLUDED.title,
                                    metadata = EXCLUDED.metadata
                            RETURNING id
                            """
                        ),
                        {
                            **scope.as_params(),
                            "event_id": event_id,
                            "source_ref": source_ref,
                            "source_version": source_version,
                            "title": source_title,
                            "metadata_json": _json(source_metadata or {}),
                        },
                    ).scalar_one()
                    source_id = str(source_id)
                    # This citation's own label (migration 0026): the sources row above is
                    # every citation's of the document and keeps the newest one's metadata.
                    label = (source_metadata or {}).get("label")
                    source_label = label if isinstance(label, str) else None

                provenance_id = conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.claim_provenance
                            (investigation_id, tenant, user_id, event_id, claim, claim_id,
                             source_id, source_version, locator, patent_claim_no,
                             stance, confidence, jurisdiction, content_id, source_label)
                        VALUES
                            (:investigation_id, :tenant, :user_id, :event_id, :claim, :claim_id,
                             :source_id, :source_version, CAST(:locator_json AS jsonb),
                             :patent_claim_no, :stance, :confidence, :jurisdiction,
                             :content_id, :source_label)
                        ON CONFLICT (event_id) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        **scope.as_params(),
                        "event_id": event_id,
                        "claim": claim,
                        "claim_id": result["claim_id"],
                        "source_id": source_id,
                        "source_version": source_version,
                        "locator_json": _json(locator),
                        "patent_claim_no": patent_claim_no,
                        "stance": stance,
                        "confidence": confidence,
                        "jurisdiction": jurisdiction,
                        "content_id": content_id,
                        "source_label": source_label,
                    },
                ).scalar_one()

                result["provenance_id"] = str(provenance_id)
                result["content_id"] = content_id
                result["source_id"] = source_id
                self._enqueue_index(conn, scope, event_id)

        if created:
            self._project_to_index(
                "upsert_memory",
                scope.tenant,
                event_id,
                claim,
                {
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                    "kind": "claim_provenance",
                    "stance": stance,
                },
                user=scope.user_id,
            )
        return result
