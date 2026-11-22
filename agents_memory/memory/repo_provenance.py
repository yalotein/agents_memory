"""Investigation provenance reads: claim ids and the evidence behind a claim (split from repo_reads)."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import text

from .error_catalog import warning
from .errors import ValidationError
from .repo_models import SCHEMA, Scope, _read_filter

# Near-match containment only (a hint, not an id): SQL's whitespace and case rules differ from
# _normalize_claim's for non-ASCII text, so ids are never computed here (claim_provenance.claim_id).
_NORM_CLAIM = r"lower(btrim(regexp_replace(p.claim, '\s+', ' ', 'g')))"


def _normalize_claim(claim: str) -> str:
    return re.sub(r"\s+", " ", claim.strip()).lower()


def claim_id(claim: str) -> str:
    """Stable id of a claim text: md5 of the normalized claim; stored as ``claim_provenance.claim_id``."""
    return hashlib.md5(_normalize_claim(claim).encode()).hexdigest()


_claim_id = claim_id  # get_provenance's ``claim_id`` parameter shadows the function
ALL_PROVENANCE_CAP = (
    500  # get_provenance with no claim: the Workbench evidence view reads one investigation
)


class _Provenance:
    """Provenance read verbs (``get_provenance`` and its claim-text alias)."""

    def provenance_for(self, scope: Scope, claim: str) -> list[dict[str, Any]]:
        """Provenance rows for ``claim`` (normalized match); see :meth:`get_provenance`."""
        return self.get_provenance(scope, claim=claim)["provenance"]

    def get_provenance(
        self, scope: Scope, *, claim_id: str | None = None, claim: str | None = None
    ) -> dict[str, Any]:
        """Return ``{claim_id, provenance}`` for one claim (scoped), with non-redacted quote text.

        At most one of ``claim_id`` / ``claim``; with neither, every claim of the
        investigation (oldest first, at most ``ALL_PROVENANCE_CAP`` rows, ``truncated``
        says when more exist) and ``claim_id`` None. A claim matches on its
        :func:`claim_id` (whitespace-collapsed, trimmed, lower-cased), so case
        and spacing do not matter. A ``claim`` with no hit adds a
        ``NEAR_MATCHES`` warning listing up to 5 claims that contain the query
        or are contained in it. The quote is returned only when its content
        row is not redacted (forget = redact => quote disappears, the
        structural provenance row stays).
        """
        if claim_id is not None and claim is not None:
            raise ValidationError(
                "pass at most one of claim_id or claim", details={"field": "claim_id"}
            )
        if claim is not None and not claim.strip():
            raise ValidationError("claim must be non-empty", details={"field": "claim"})
        cid = _claim_id(claim) if claim is not None else claim_id
        cap = ALL_PROVENANCE_CAP if cid is None else None  # LIMIT NULL: no limit for one claim
        match_sql = "" if cid is None else "AND p.claim_id = :claim_id"
        filter_sql, filter_params = _read_filter(scope, alias="p.")
        params = {
            **filter_params,
            "investigation_id": scope.event_group_id(),
            "claim_id": cid,
            "cap": None if cap is None else cap + 1,
        }
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT p.id, p.claim, p.stance, p.source_version, p.locator,
                           p.patent_claim_no, p.confidence, p.jurisdiction,
                           p.created_at,
                           s.source_ref, s.title AS source_title, c.content, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE {filter_sql}
                      AND p.investigation_id = :investigation_id
                      {match_sql}
                    ORDER BY p.created_at, p.id
                    LIMIT :cap
                    """
                ),
                params,
            ).all()
            near = []
            if not rows and claim is not None:
                near = conn.execute(
                    text(
                        f"""
                        SELECT DISTINCT ON (p.claim_id) p.claim_id, p.claim
                        FROM {SCHEMA}.claim_provenance p
                        WHERE {filter_sql}
                          AND p.investigation_id = :investigation_id
                          AND (strpos({_NORM_CLAIM}, :q) > 0 OR strpos(:q, {_NORM_CLAIM}) > 0)
                        ORDER BY p.claim_id, p.created_at
                        LIMIT 5
                        """
                    ),
                    {**params, "q": _normalize_claim(claim)},
                ).all()
        out: list[dict[str, Any]] = []
        for r in rows:
            redacted = bool(r.redacted)
            out.append(
                {
                    "provenance_id": str(r.id),
                    "claim": r.claim,
                    "stance": r.stance,
                    "source_ref": r.source_ref,
                    "source_title": r.source_title,
                    "source_version": r.source_version,
                    "locator": r.locator,
                    "patent_claim_no": r.patent_claim_no,
                    "confidence": float(r.confidence) if r.confidence is not None else None,
                    "jurisdiction": r.jurisdiction,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "quote": None if redacted else r.content,
                    "redacted": redacted,
                }
            )
        result: dict[str, Any] = {"claim_id": cid, "provenance": out[:cap]}
        if cap is not None:
            result["truncated"] = len(out) > cap
        if near:
            candidates = [{"claim_id": r.claim_id, "claim": r.claim} for r in near]
            result["warnings"] = [warning("NEAR_MATCHES", {"candidates": candidates})]
        return result
