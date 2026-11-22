"""Investigation read verbs: list, recall, ruled-out and provenance."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import text

from .error_catalog import warning
from .errors import ValidationError
from .repo_models import (
    SCHEMA,
    VERB_START,
    Recall,
    Scope,
    _parse_time_window,
    _read_filter,
)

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


class _Reads:
    """Investigation read verbs."""

    # -- public API: reads --------------------------------------------------

    def list_investigations(
        self,
        scope: Scope,
        *,
        since: str | None = None,
        until: str | None = None,
        namespace: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List investigations visible in ``scope``, newest first, ``limit`` rows from ``offset``.

        Listing happens before the caller has selected an ``investigation_id``,
        so only the ``Scope``'s owner dimensions matter here. The same
        isolation rule still applies, via :func:`_read_filter`: a personal
        scope sees strictly its own rows; a shared (team) scope sees the union
        of all members' rows in the tenant (the repo does NOT re-check
        membership — the resolver owns authorization). The optional half-open
        window ``[since, until)`` restricts the activity each CTE sees — an
        investigation surfaces only if something happened inside the window.

        The optional ``namespace`` filter restricts the listing to event
        groups that belong to that namespace (window-independent — it decides
        what a group IS, not when it moved).  Event rows do not carry a
        namespace column: ``memory_recorded`` payloads declare theirs, so
        those groups match on ``payload->>'namespace'``.  The investigation
        namespace is identified structurally — its groups are exactly those
        opened by an ``investigation_started`` event (``start_investigation``
        only accepts an investigation scope), which is also what de-noises
        the listing: general-memory event groups (uuid5 group ids, title-less)
        never carry that verb.  One known edge: a finding recorded without
        ever calling ``start_investigation`` lands in a start-less group and
        is not matched by ``namespace="investigation"`` (the same edge the
        CLI's display-side heuristic has).
        """
        since_dt, until_dt = _parse_time_window(since, until)
        filter_sql, filter_params = _read_filter(scope)
        window_conditions = ""
        params: dict[str, Any] = dict(filter_params)
        if since_dt is not None:
            window_conditions += " AND created_at >= :since"
            params["since"] = since_dt
        if until_dt is not None:
            window_conditions += " AND created_at < :until"
            params["until"] = until_dt

        namespace_conditions = ""
        if namespace is not None:
            if not namespace.strip():
                raise ValidationError(
                    "namespace must be a non-empty string",
                    details={"field": "namespace"},
                )
            if namespace == "investigation":
                namespace_conditions = (
                    f"AND EXISTS (SELECT 1 FROM {SCHEMA}.investigation_events se"
                    " WHERE se.investigation_id = i.investigation_id"
                    f" AND {filter_sql}"
                    " AND se.verb = :start_verb)"
                )
            else:
                namespace_conditions = (
                    f"AND EXISTS (SELECT 1 FROM {SCHEMA}.investigation_events se"
                    " WHERE se.investigation_id = i.investigation_id"
                    f" AND {filter_sql}"
                    " AND se.payload ->> 'namespace' = :namespace)"
                )
                params["namespace"] = namespace

        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            rows = conn.execute(
                text(
                    f"""
                    WITH scoped_events AS (
                        SELECT id, investigation_id, verb, payload, created_at
                        FROM {SCHEMA}.investigation_events
                        WHERE {filter_sql}
                          {window_conditions}
                    ),
                    investigations AS (
                        SELECT investigation_id, max(created_at) AS last_activity
                        FROM scoped_events
                        GROUP BY investigation_id
                    ),
                    titles AS (
                        SELECT DISTINCT ON (investigation_id)
                               investigation_id,
                               NULLIF(payload ->> 'title', '') AS title
                        FROM scoped_events
                        WHERE verb = :start_verb
                          AND NULLIF(payload ->> 'title', '') IS NOT NULL
                        ORDER BY investigation_id, created_at DESC, id DESC
                    ),
                    finding_counts AS (
                        SELECT investigation_id, count(*) AS finding_count
                        FROM {SCHEMA}.findings
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    ),
                    ruled_out_counts AS (
                        SELECT investigation_id, count(*) AS ruled_out_count
                        FROM {SCHEMA}.ruled_out
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    ),
                    provenance_counts AS (
                        SELECT investigation_id, count(*) AS provenance_count
                        FROM {SCHEMA}.claim_provenance
                        WHERE {filter_sql}
                          {window_conditions}
                        GROUP BY investigation_id
                    )
                    SELECT i.investigation_id,
                           t.title,
                           COALESCE(f.finding_count, 0) AS finding_count,
                           COALESCE(r.ruled_out_count, 0) AS ruled_out_count,
                           COALESCE(p.provenance_count, 0) AS provenance_count,
                           i.last_activity
                    FROM investigations i
                    LEFT JOIN titles t USING (investigation_id)
                    LEFT JOIN finding_counts f USING (investigation_id)
                    LEFT JOIN ruled_out_counts r USING (investigation_id)
                    LEFT JOIN provenance_counts p USING (investigation_id)
                    WHERE 1 = 1
                      {namespace_conditions}
                    ORDER BY i.last_activity DESC, i.investigation_id
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {**params, "start_verb": VERB_START, "limit": limit, "offset": offset},
            ).all()

        return [
            {
                "id": str(r.investigation_id),
                "title": r.title,
                "finding_count": int(r.finding_count),
                "ruled_out_count": int(r.ruled_out_count),
                "provenance_count": int(r.provenance_count),
                "last_activity": r.last_activity.isoformat(),
            }
            for r in rows
        ]

    def recall(
        self,
        scope: Scope,
        *,
        use_llm: bool = True,
        since: str | None = None,
        until: str | None = None,
        budget_chars: int | None = None,
        with_items: bool = False,
    ) -> Recall:
        """Return a COMPRESSION of the investigation — not a raw timeline.

        Hybrid pipeline (see :mod:`agents_memory.memory.recall`):
          1. read the scoped projection rows (selection NEVER re-scopes — the
             rows are exactly what :func:`_read_filter` admits: personal =
             ``(tenant, user, investigation_id)``, shared = the whole team's
             investigation), each SELECT bounded by a SQL LIMIT (generous headroom
             over the selection-layer count caps — see
             :func:`recall.recall_fetch_limits`) so a long investigation never
             loads unbounded history;
          2. :func:`select_salient` — deterministic SELECTION into four genuinely
             distinct axes (priorities / settled / gaps / real citations);
          3. :func:`narrate` — LLM prose if a key is configured, else a stable
             deterministic heuristic narrative built from the slice.

        The four-axis envelope (``what_matters_now / decided / still_open /
        why``) is preserved verbatim regardless of which narrative path runs.

        The optional half-open window ``[since, until)`` (ISO-8601; ``since``
        inclusive, ``until`` exclusive; naive values read as UTC) filters the
        FINDINGS / RULED-OUT / PROVENANCE rows feeding the compression — i.e.
        "what changed in this window" — while the investigation itself must
        still exist outside the window (existence is not window-filtered).

        The optional ``budget_chars`` (positive int; ``None`` = unbounded,
        the legacy shape) packs the envelope highest-salience-first under a
        deterministic char budget and attaches a ``budget`` honesty block to
        the result: ``{limit, used, dropped: {axis: n}, fetch: {table:
        {limit, returned}}}``. Count caps (top-N, citations-per-claim) still
        apply before packing; ``fetch.returned == fetch.limit`` signals the
        SQL layer may have left rows behind.

        ``with_items`` adds ``items``, the axes again as codes (I18N-10), packed last under the
        same budget; agents read the strings, so it is off unless a client asks (NEW-067).
        """
        from .recall import (
            FindingRow,
            ProvenanceRow,
            RuledOutRow,
            heuristic_narrative,
            narrate,
            pack_envelope,
            recall_fetch_limits,
            select_salient,
            validate_budget_chars,
        )

        budget_chars = validate_budget_chars(budget_chars)
        limits = recall_fetch_limits()

        since_dt, until_dt = _parse_time_window(since, until)
        window_conditions = ""
        prov_conditions = ""
        filter_sql, filter_params = _read_filter(scope)
        prov_filter_sql, _ = _read_filter(scope, alias="p.")
        params: dict[str, Any] = {**scope.as_params(), **filter_params}
        params["findings_limit"] = limits["findings"]
        params["ruled_limit"] = limits["ruled_out"]
        params["prov_limit"] = limits["provenance"]
        if since_dt is not None:
            window_conditions += " AND created_at >= :since"
            prov_conditions += " AND p.created_at >= :since"
            params["since"] = since_dt
        if until_dt is not None:
            window_conditions += " AND created_at < :until"
            prov_conditions += " AND p.created_at < :until"
            params["until"] = until_dt

        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            self._assert_exists(conn, scope)

            findings = conn.execute(
                text(
                    f"""
                    SELECT summary, status, detail FROM {SCHEMA}.findings
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                      {window_conditions}
                    ORDER BY created_at DESC, id DESC
                    LIMIT :findings_limit
                    """
                ),
                params,
            ).all()

            ruled = conn.execute(
                text(
                    f"""
                    SELECT direction, reason FROM {SCHEMA}.ruled_out
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                      {window_conditions}
                    ORDER BY created_at DESC, id DESC
                    LIMIT :ruled_limit
                    """
                ),
                params,
            ).all()

            # Full provenance rows (NOT just counts) so `why` carries real
            # citations. Quote is suppressed when the content row is redacted
            # (forget = redact => the quote disappears, the link stays).
            prov = conn.execute(
                text(
                    f"""
                    SELECT p.claim, p.stance, p.confidence, p.locator,
                           s.source_ref, c.content AS quote, c.redacted
                    FROM {SCHEMA}.claim_provenance p
                    LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
                    LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
                    WHERE {prov_filter_sql}
                      AND p.investigation_id = :investigation_id
                      {prov_conditions}
                    ORDER BY p.created_at DESC, p.id DESC
                    LIMIT :prov_limit
                    """
                ),
                params,
            ).all()

        # Fetched newest first so the LIMIT drops the oldest rows; seq stays oldest-first.
        findings, ruled, prov = findings[::-1], ruled[::-1], prov[::-1]
        finding_rows = [
            FindingRow(summary=r.summary, status=r.status, detail=dict(r.detail or {}), seq=i)
            for i, r in enumerate(findings)
        ]
        ruled_rows = [RuledOutRow(direction=d, reason=rsn) for (d, rsn) in ruled]
        prov_rows = [
            ProvenanceRow(
                claim=r.claim,
                stance=r.stance,
                source_ref=r.source_ref,
                quote=(None if bool(r.redacted) else r.quote),
                confidence=float(r.confidence) if r.confidence is not None else None,
                locator=dict(r.locator or {}),
                seq=i,
            )
            for i, r in enumerate(prov)
        ]

        slice_ = select_salient(
            investigation_id=scope.investigation_id,
            findings=finding_rows,
            ruled_out=ruled_rows,
            provenance=prov_rows,
        )
        envelope = narrate(slice_) if use_llm else heuristic_narrative(slice_)
        if with_items:
            envelope["items"] = (
                slice_.items
            )  # deterministic codes, whichever narrative ran (I18N-10)

        budget: dict[str, Any] | None = None
        if budget_chars is not None:
            envelope, budget = pack_envelope(envelope, limit=budget_chars)
            budget["fetch"] = {
                "findings": {"limit": limits["findings"], "returned": len(findings)},
                "ruled_out": {"limit": limits["ruled_out"], "returned": len(ruled)},
                "provenance": {"limit": limits["provenance"], "returned": len(prov)},
            }
            envelope["budget"] = budget

        return Recall(
            investigation_id=scope.investigation_id,
            what_matters_now=envelope["what_matters_now"],
            decided=envelope["decided"],
            still_open=envelope["still_open"],
            why=envelope["why"],
            items=envelope.get("items"),
            budget=budget,
            warnings=envelope.get("warnings", []),
        )

    def what_have_we_ruled_out(
        self, scope: Scope, *, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        """Scoped ruled-out directions with reasons, oldest first, ``limit`` from ``offset``."""
        filter_sql, filter_params = _read_filter(scope)
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            self._assert_exists(conn, scope)
            rows = conn.execute(
                text(
                    f"""
                    SELECT direction, reason, created_at FROM {SCHEMA}.ruled_out
                    WHERE {filter_sql}
                      AND investigation_id = :investigation_id
                    ORDER BY created_at, id
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {
                    **filter_params,
                    "investigation_id": scope.event_group_id(),
                    "limit": limit,
                    "offset": offset,
                },
            ).all()
        return [{"direction": d, "reason": r, "created_at": ts.isoformat()} for (d, r, ts) in rows]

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
