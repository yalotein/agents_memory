"""General memory verbs: forget (by id or in scope) and the namespace listing (split out)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy import text

from .errors import InvestigationNotFound
from .repo_memories import _memory_uuid
from .repo_models import SCHEMA, Scope, _parse_time_window, _read_filter


class _MemoryForget:
    """Forget and list over the ``memories`` table (the verb constants are on :class:`_Memories`)."""

    def forget_by_id(self, scope: Scope, memory_id: str) -> dict[str, Any]:
        """Forget a memory located by id within ``scope.tenant``, in any namespace or thread.

        Finds the row's ``(namespace, thread_id)`` and runs :meth:`forget_memory`
        there, so the author check, owner override and audit event are unchanged.
        """
        with self._connect(tenant=scope.tenant, user=scope.user_id) as conn:
            row = conn.execute(
                text(
                    f"SELECT namespace, thread_id FROM {SCHEMA}.memories WHERE tenant = :tenant AND id = :memory_id"
                ),
                {"tenant": scope.tenant, "memory_id": str(_memory_uuid(memory_id))},
            ).first()
        if row is None:
            raise InvestigationNotFound("memory not found", details={"memory_id": memory_id})
        return self.forget_memory(
            replace(scope, namespace=row.namespace, thread_id=row.thread_id), memory_id
        )

    def forget_memory(self, scope: Scope, memory_id: str) -> dict[str, Any]:
        """Soft-delete a memory: mark it forgotten and leave no text of its own behind.

        The row keeps its structure (scope, kind, event id) and loses its content and its
        tags, which are the caller's free text; its ``claim_content`` row is marked redacted
        and cleared, as :meth:`redact_claim_content` clears a citation's.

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
                        SET status = 'forgotten', content = NULL, tags = '{{}}'::jsonb,
                            updated_at = now()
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
                        SET status = 'forgotten', content = NULL, tags = '{{}}'::jsonb,
                            updated_at = now()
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
                        SET redacted = true, content = NULL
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
        limit: int | None = 50,
        offset: int = 0,  # None: every row (LIMIT NULL)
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
