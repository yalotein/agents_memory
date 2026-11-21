"""General memory verbs: remember, recall, forget and list."""

from __future__ import annotations

import uuid as _uuid
from dataclasses import replace
from typing import Any, ClassVar

from sqlalchemy import text

from . import idempotency
from .errors import (
    InvestigationNotFound,
    ValidationError,
)
from .repo_models import (
    SCHEMA,
    Scope,
    _json,
    _parse_time_window,
    _read_filter,
)


def _memory_uuid(memory_id: str) -> _uuid.UUID:
    if not memory_id or not memory_id.strip():
        raise ValidationError("memory_id must be non-empty")
    try:
        return _uuid.UUID(str(memory_id))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError("memory_id must be a valid UUID", details={"field": "memory_id"}) from exc


class _Memories:
    """General memory verbs."""

    # -----------------------------------------------------------------------
    # General memory verbs (agent-agnostic remember / recall / forget).
    # -----------------------------------------------------------------------

    VERB_MEMORY = "memory_recorded"
    VERB_FORGET = "memory_forgotten"
    VERB_FORGET_OWNER_OVERRIDE = "memory_forgotten_owner_override"
    _MEMORY_KINDS: ClassVar[set[str]] = {
        "preference",
        "fact",
        "episode",
        "decision",
        "note",
        "summary",
    }

    def record_memory(
        self,
        scope: Scope,
        content: str,
        *,
        kind: str = "note",
        tags: dict[str, Any] | None = None,
        status: str = "active",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Store a general memory row scoped to (tenant, user, namespace, thread_id)."""
        if not content or not content.strip():
            raise ValidationError("content must be non-empty")
        if scope.namespace == "investigation":  # reserved for the investigation verbs
            raise ValidationError("namespace 'investigation' is reserved", details={"field": "namespace"})
        if kind not in self._MEMORY_KINDS:
            raise ValidationError(f"kind must be one of {sorted(self._MEMORY_KINDS)}", details={"field": "kind"})
        if status not in {"active", "forgotten"}:
            raise ValidationError("status must be 'active' or 'forgotten'", details={"field": "status"})

        tags = tags or {}
        payload = {
            "namespace": scope.namespace,
            "thread_id": scope.thread_id,
            "kind": kind,
            "tags": tags,
            "status": status,
        }

        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            event_id, created = self._append_event(
                conn,
                scope,
                self.VERB_MEMORY,
                payload,
                idempotency_key,
                {"content": content, "kind": kind},
            )

            # Store content in redactable claim_content table for forget support.
            # ONLY on first write: on idempotent replay the memories INSERT
            # below ON-CONFLICTs and the fresh content_id would be discarded —
            # an orphan duplicate row holding PII that no forget can reach.
            content_id: Any = None
            if created:
                content_row = conn.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.claim_content (content, tenant)
                        VALUES (:content, :tenant)
                        RETURNING id
                        """
                    ),
                    {"content": content.strip(), "tenant": scope.tenant},
                ).first()
                content_id = content_row[0] if content_row is not None else None

            memory_row = conn.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.memories
                        (tenant, user_id, investigation_id, namespace, thread_id,
                         kind, content, tags, event_id, status, content_id)
                    VALUES
                        (:tenant, :user_id, :investigation_id, :namespace, :thread_id,
                         :kind, :content, CAST(:tags AS jsonb), :event_id, :status, :content_id)
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING id, created_at
                    """
                ),
                {
                    **scope.as_params(),
                    "kind": kind,
                    "content": content.strip(),
                    "tags": _json(tags),
                    "event_id": event_id,
                    "status": status,
                    "content_id": content_id,
                },
            ).first()

            if memory_row is None:
                # Idempotent replay: fetch the existing row.
                memory_row = conn.execute(
                    text(
                        f"""
                        SELECT id, created_at, kind, status FROM {SCHEMA}.memories
                        WHERE event_id = :event_id
                          AND tenant = :tenant
                          AND user_id = :user_id
                          AND namespace = :namespace
                          AND thread_id = :thread_id
                        """
                    ),
                    {**scope.as_params(), "event_id": event_id},
                ).first()
                # Report the stored row: a replay onto a forgotten memory says so (status 'forgotten').
                kind, status = memory_row[2], memory_row[3]
            if created:
                self._enqueue_index(conn, scope, event_id)

        if created:
            self._project_to_index(
                "upsert_memory", scope.tenant, event_id, content.strip(),
                {"namespace": scope.namespace, "thread_id": scope.thread_id, "kind": kind, "status": status,
                 "memory_id": str(memory_row[0])},  # a search_memory hit can be forgotten by it (MIFC-07)
                user=scope.user_id,
            )

        return {
            "memory_id": str(memory_row[0]),
            "event_id": str(event_id),
            "namespace": scope.namespace,
            "thread_id": scope.thread_id,
            "kind": kind,
            "status": status,
            "created_at": memory_row[1].isoformat() if memory_row[1] else None,
        }

    def memory_for_key(self, scope: Scope, idempotency_key: str) -> dict[str, Any] | None:
        """The memory written under ``idempotency_key`` in ``scope``: ``{memory_id, content, kind}`` or None."""
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            found = idempotency.find_event(conn, scope, idempotency_key)
            if found is None:
                return None
            row = conn.execute(
                text(
                    "SELECT m.id, CASE WHEN c.redacted THEN NULL ELSE coalesce(c.content, m.content) END AS content,"
                    f" m.kind FROM {SCHEMA}.memories m LEFT JOIN {SCHEMA}.claim_content c ON c.id = m.content_id"
                    " WHERE m.event_id = :event_id AND m.tenant = :tenant"
                ),
                {"event_id": found[0], "tenant": scope.tenant},
            ).first()
        return {"memory_id": str(row.id), "content": row.content, "kind": row.kind} if row else None

    def recall_memories(
        self,
        scope: Scope,
        *,
        query: str | None = None,
        kind: str | None = None,
        limit: int = 10,
        since: str | None = None,
        until: str | None = None,
        cross_scope: bool = False,
        with_total: bool = False,
    ) -> Any:
        """Return active memories scoped to the namespace/thread, newest first.

        ``with_total`` returns ``(rows, total)``, total counting every match before ``limit``.

        Optional half-open time window ``[since, until)`` (ISO-8601; ``since``
        inclusive, ``until`` exclusive; naive values read as UTC). Default
        scope is the exact ``(namespace, thread_id)`` pair; ``cross_scope=True``
        opts in to unioning EVERY namespace/thread this identity owns — the
        :func:`_read_filter` conditions are always enforced, so cross-scope
        recall can never cross the identity boundary: the caller's own rows
        for a personal scope, the whole team's rows for a shared one.
        """
        if limit < 1:
            raise ValidationError("limit must be >= 1", details={"field": "limit"})
        since_dt, until_dt = _parse_time_window(since, until)

        filter_sql, filter_params = _read_filter(scope, alias="m.")
        conditions = [
            filter_sql,
            "m.status = 'active'",
        ]
        params: dict[str, Any] = dict(filter_params)
        if not cross_scope:
            conditions.append("m.namespace = :namespace")
            conditions.append("m.thread_id = :thread_id")
            params["namespace"] = scope.namespace
            params["thread_id"] = scope.thread_id
        if kind:
            conditions.append("m.kind = :kind")
            params["kind"] = kind
        if query:
            conditions.append("(m.content ILIKE :query OR m.tags::text ILIKE :query)")
            params["query"] = f"%{query}%"
        if since_dt is not None:
            conditions.append("m.created_at >= :since")
            params["since"] = since_dt
        if until_dt is not None:
            conditions.append("m.created_at < :until")
            params["until"] = until_dt

        where_clause = " AND ".join(conditions)
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT m.id, m.namespace, m.thread_id, m.kind, m.content,
                           m.tags, m.status, m.event_id, m.created_at,
                           m.user_id, count(*) OVER () AS total
                    FROM {SCHEMA}.memories m
                    WHERE {where_clause}
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT :limit
                    """
                ),
                {**params, "limit": limit},
            ).all()

        out = [
            {
                "memory_id": str(r.id),
                "namespace": r.namespace,
                "thread_id": r.thread_id,
                "kind": r.kind,
                "content": r.content,
                "tags": r.tags,
                "status": r.status,
                "event_id": str(r.event_id),
                "author_user_id": r.user_id,  # the Workbench hides Delete where forget would refuse
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
        return (out, rows[0].total if rows else 0) if with_total else out

    def forget_by_id(self, scope: Scope, memory_id: str) -> dict[str, Any]:
        """Forget a memory located by id within ``scope.tenant``, in any namespace or thread.

        Finds the row's ``(namespace, thread_id)`` and runs :meth:`forget_memory`
        there, so the author check, owner override and audit event are unchanged.
        """
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            row = conn.execute(
                text(f"SELECT namespace, thread_id FROM {SCHEMA}.memories WHERE tenant = :tenant AND id = :memory_id"),
                {"tenant": scope.tenant, "memory_id": str(_memory_uuid(memory_id))},
            ).first()
        if row is None:
            raise InvestigationNotFound("memory not found", details={"memory_id": memory_id})
        return self.forget_memory(replace(scope, namespace=row.namespace, thread_id=row.thread_id), memory_id)

    def forget_memory(self, scope: Scope, memory_id: str) -> dict[str, Any]:
        """Soft-delete a memory: mark forgotten and redact its content.

        Author-only by default: the row must belong to the caller's
        ``(tenant, user_id, namespace, thread_id)`` — a teammate's attempt
        collapses to :class:`InvestigationNotFound`, learning nothing (design
        §4.6). Under a shared (team) scope a missed author lookup escalates
        exactly once: the caller's role is re-read from ``memberships`` ON THE
        SAME TRANSACTION (resolve-time data is never trusted — a demote
        mid-request is caught), and ``role = 'owner'`` proceeds against the
        tenant-scoped row, auditing under :data:`VERB_FORGET_OWNER_OVERRIDE`
        with ``actor_sub`` taken from the scope, never from caller input. Any
        other role collapses to NOT_FOUND like any miss. Personal scopes never
        consult ``memberships``.

        Idempotent: forgetting an already-forgotten memory is a no-op success
        that appends no second event.

        Returns ``{memory_id, status, event_id, owner_override, deleted,
        already_deleted}`` (``deleted`` when this call forgot it) — the
        ``event_id`` (the recorded-memory event id, already selected with the
        row) is what the index purge seam ``RagflowIndex.delete_memory(tenant,
        event_id)`` needs.
        """
        mid = _memory_uuid(memory_id)
        with self._begin(tenant=scope.tenant, user=scope.user_id) as conn:
            row = conn.execute(
                text(
                    f"""
                    SELECT m.id, m.event_id, m.content_id, m.status
                    FROM {SCHEMA}.memories m
                    WHERE m.id = :memory_id
                      AND m.tenant = :tenant
                      AND m.user_id = :user_id
                      AND m.namespace = :namespace
                      AND m.thread_id = :thread_id
                    """
                ),
                {
                    "memory_id": str(mid),
                    "tenant": scope.tenant,
                    "user_id": scope.user_id,
                    "namespace": scope.namespace,
                    "thread_id": scope.thread_id,
                },
            ).first()
            owner_override = False
            if row is None and scope.shared and self._caller_role(conn, scope) == "owner":
                # Owner override (design §4.6): same-connection role fetch,
                # then a tenant-scoped re-lookup; only 'owner' proceeds.
                row = conn.execute(
                    text(
                        f"""
                            SELECT m.id, m.event_id, m.content_id, m.status
                            FROM {SCHEMA}.memories m
                            WHERE m.id = :memory_id
                              AND m.tenant = :tenant
                              AND m.namespace = :namespace
                              AND m.thread_id = :thread_id
                            """
                    ),
                    {
                        "memory_id": str(mid),
                        "tenant": scope.tenant,
                        "namespace": scope.namespace,
                        "thread_id": scope.thread_id,
                    },
                ).first()
                owner_override = row is not None
            if row is None:
                raise InvestigationNotFound(
                    "memory not found",
                    details={"memory_id": memory_id},
                )
            if row.status == "forgotten":
                return {
                    "memory_id": str(row.id),
                    "status": "forgotten",
                    "event_id": str(row.event_id),
                    "owner_override": owner_override,
                    "deleted": False,
                    "already_deleted": True,
                }

            payload: dict[str, Any] = {
                "namespace": scope.namespace,
                "thread_id": scope.thread_id,
                "memory_id": str(row.id),
            }
            if owner_override:
                payload["actor_sub"] = scope.user_id
            self._append_event(
                conn,
                scope,
                self.VERB_FORGET_OWNER_OVERRIDE if owner_override else self.VERB_FORGET,
                payload,
                None,
            )

            if owner_override:
                # The row belongs to another member, so the author-scoped
                # UPDATE below would miss it. ``id`` is the PRIMARY KEY and
                # the re-lookup above already gated it, so id + tenant is
                # exact.
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.memories
                        SET status = 'forgotten', content = NULL, updated_at = now()
                        WHERE id = :memory_id
                          AND tenant = :tenant
                        """
                    ),
                    {"memory_id": str(row.id), "tenant": scope.tenant},
                )
            else:
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.memories
                        SET status = 'forgotten', content = NULL, updated_at = now()
                        WHERE id = :memory_id
                          AND tenant = :tenant
                          AND user_id = :user_id
                          AND namespace = :namespace
                          AND thread_id = :thread_id
                        """
                    ),
                    {
                        "memory_id": str(row.id),
                        "tenant": scope.tenant,
                        "user_id": scope.user_id,
                        "namespace": scope.namespace,
                        "thread_id": scope.thread_id,
                    },
                )

            if row.content_id:
                conn.execute(
                    text(
                        f"""
                        UPDATE {SCHEMA}.claim_content
                        SET redacted = true
                        WHERE id = :content_id
                        """
                    ),
                    {"content_id": str(row.content_id)},
                )

            return {
                "memory_id": str(row.id),
                "status": "forgotten",
                "event_id": str(row.event_id),
                "owner_override": owner_override,
                "deleted": True,
                "already_deleted": False,
            }

    def list_memories(
        self,
        scope: Scope,
        *,
        since: str | None = None,
        until: str | None = None,
        limit: int | None = 50, offset: int = 0,  # None: every row (LIMIT NULL)
    ) -> list[dict[str, Any]]:
        """Return (namespace, thread_id) summaries, newest first, ``limit`` rows from ``offset``.

        Scoped by :func:`_read_filter`: a personal scope summarizes only its
        own rows; a shared (team) scope summarizes the union of all members'
        rows in the tenant. ``memory_count`` counts only active (non-forgotten)
        memories, but the summary itself includes namespaces whose memories
        have all been forgotten so the audit trail remains discoverable. The
        optional half-open window ``[since, until)`` restricts which memories
        count — summaries then reflect in-window activity only.
        """
        since_dt, until_dt = _parse_time_window(since, until)
        filter_sql, filter_params = _read_filter(scope)
        conditions = [filter_sql]
        params: dict[str, Any] = dict(filter_params)
        if since_dt is not None:
            conditions.append("created_at >= :since")
            params["since"] = since_dt
        if until_dt is not None:
            conditions.append("created_at < :until")
            params["until"] = until_dt
        where_clause = " AND ".join(conditions)
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT namespace, thread_id,
                           count(*) FILTER (WHERE status = 'active') AS memory_count,
                           max(created_at) AS last_activity
                    FROM {SCHEMA}.memories
                    WHERE {where_clause}
                    GROUP BY namespace, thread_id
                    ORDER BY last_activity DESC, namespace, thread_id
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {**params, "limit": limit, "offset": offset},
            ).all()
        return [
            {
                "namespace": r.namespace,
                "thread_id": r.thread_id,
                "memory_count": r.memory_count,
                "last_activity": r.last_activity.isoformat() if r.last_activity else None,
            }
            for r in rows
        ]
