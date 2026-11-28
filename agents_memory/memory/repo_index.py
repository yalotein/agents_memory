"""Best-effort RAGFlow index projection: worker pool, counters and the mixin."""

from __future__ import annotations

import atexit
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import index_outbox
from .ragflow_index import acting

# Keeps the original logger name so caplog filters and log routing are unchanged.
logger = logging.getLogger("agents_memory.memory.repo")

# Best-effort background projection into the RAGFlow semantic index.  A small
# fixed pool keeps the number of concurrent OpenRouter embedding calls bounded.
_INDEX_WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ragflow-index-")


def _read_index_queue_cap() -> int:
    """Cap on pending (queued + running) index projections (REL-04).

    The pool's internal work queue is unbounded, so under a slow or down
    RAGFlow the projections would pile up in memory without limit.  A
    malformed env value falls back to the default rather than crashing import.
    """
    try:
        return max(1, int(os.getenv("AGENTS_MEMORY_INDEX_QUEUE_CAP", "1000")))
    except ValueError:
        return 1000


_INDEX_QUEUE_CAP = _read_index_queue_cap()
_INDEX_SUBMIT_LOCK = threading.Lock()
_index_pending = 0
_index_dropped = 0
_index_succeeded = 0
_index_failed = 0


def _index_projection_stats() -> dict[str, int]:
    """Backpressure counters for the background index-projection queue."""
    with _INDEX_SUBMIT_LOCK:
        return {
            "pending": _index_pending,
            "dropped": _index_dropped,
            "succeeded": _index_succeeded,
            "failed": _index_failed,
            "cap": _INDEX_QUEUE_CAP,
        }


def _index_submit_or_drop() -> bool:
    """True when a projection may proceed; False when the cap forced a drop."""
    global _index_pending, _index_dropped  # module-level backpressure counters
    with _INDEX_SUBMIT_LOCK:
        if _index_pending >= _INDEX_QUEUE_CAP:
            _index_dropped += 1
            return False
        _index_pending += 1
        return True


def _index_release() -> None:
    global _index_pending  # module-level backpressure counter
    with _INDEX_SUBMIT_LOCK:
        _index_pending -= 1


def _index_record_result(success: bool) -> None:
    global _index_succeeded, _index_failed
    with _INDEX_SUBMIT_LOCK:
        if success:
            _index_succeeded += 1
        else:
            _index_failed += 1


def _shutdown_index_workers() -> None:
    try:
        _INDEX_WORKERS.shutdown(wait=False)
    except Exception:
        logger.debug("index worker pool shutdown failed", exc_info=True)


atexit.register(_shutdown_index_workers)


class _IndexProjection:
    """Projects committed writes into the derived RAGFlow index."""

    def _index_live(self) -> bool:
        return self._index is not None and not getattr(self._index, "is_noop", False)

    def _enqueue_index(self, conn: Any, scope: Any, event_id: str) -> None:
        """Inside the write's transaction: the copy is owed until the outbox row is settled."""
        if self._index_live():
            index_outbox.enqueue(
                conn, tenant=scope.tenant, user=scope.user_id, event_id=str(event_id)
            )

    def _settle_outbox(
        self, tenant: str, user: str | None, event_id: str, error: str | None
    ) -> None:
        try:
            with self._begin(tenant=tenant, user=user) as conn:
                index_outbox.settle(conn, str(event_id), error)
        except Exception as exc:  # the row stays, so the drain copies it again
            logger.warning("index outbox settle for %s failed: %s", event_id, type(exc).__name__)

    def _reconcile_source(
        self, index: Any, tenant: str, user: str | None, event_id: str
    ) -> str | None:
        """After a confirmed copy: the error to keep the outbox row with, or None: nothing is owed.

        The copy used the text captured at write time, so it never saw a forget, a redaction or a
        purge that landed while it waited on the worker pool. What the drain does after each copy
        (``index_outbox.drain``) is done here: the source is checked again and, when it is gone,
        the copy is deleted. The check runs in the writing caller's checked context, as the settle
        does: under row-level security the drain's own plain transaction would see no source and
        delete every fresh copy. The row stays for the drain when that check fails or the delete
        is not confirmed; the drain re-checks and cleans up.
        """
        try:
            with self._begin(tenant=tenant, user=user) as conn:
                gone = not index_outbox.has_source(conn, event_id)
        except Exception as exc:  # the type only: exception text can carry URLs and hostnames
            return type(exc).__name__
        if not gone:
            return None
        return None if index.delete_memory(tenant, event_id) is True else "no_success"

    def _project_to_index(
        self,
        fn_name: str,
        *args: Any,
        user: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Fire a best-effort RAGFlow index projection off the critical path.

        The authoritative Postgres write has already committed; this is purely
        derived-state maintenance.  Failures are logged and swallowed so a down
        or slow RAGFlow can never fail a memory write.  The shared pool's work
        queue is capped (REL-04): when the pending count hits the cap the
        submission is dropped and counted instead of piling up in memory, and
        a warning is logged — under a sustained outage that is one warning per
        dropped write, which is the honest operator signal. The write enqueued an outbox
        row (RC-43): a confirmed copy deletes it, a failed one backs it off, and a dropped
        or lost one stays for ``python -m agents_memory.memory.index_outbox drain``.
        """
        if not self._index_live():
            return
        tenant, event_id = args[0], args[1]

        if not _index_submit_or_drop():
            logger.warning(
                "RAGFlow index projection %s dropped: pending at cap %d (%d dropped total)",
                fn_name,
                _INDEX_QUEUE_CAP,
                _index_projection_stats()["dropped"],
            )
            return

        def _run() -> None:
            try:
                # Under RLS a team's binding is readable only in the writing member's context.
                index = acting(self._index, user)
                succeeded = getattr(index, fn_name)(*args, **kwargs) is True
                _index_record_result(succeeded)
                owed = (
                    self._reconcile_source(index, tenant, user, event_id)
                    if succeeded
                    else "no_success"
                )
                self._settle_outbox(tenant, user, event_id, owed)
                if owed and succeeded:  # the copy is made; its row stays for the drain
                    logger.warning(
                        "RAGFlow index projection %s keeps its outbox row for the drain: %s",
                        fn_name,
                        owed,
                    )
                elif not succeeded:
                    logger.warning("RAGFlow index projection %s returned no success", fn_name)
            except Exception as exc:
                _index_record_result(False)
                self._settle_outbox(tenant, user, event_id, type(exc).__name__)
                logger.warning(
                    "RAGFlow index projection %s failed (best-effort): %s",
                    fn_name,
                    exc,
                    exc_info=False,
                )
            finally:
                _index_release()

        if self._bind is not None:  # a bound (test) transaction's connection cannot cross threads
            _run()
            return
        try:
            _INDEX_WORKERS.submit(_run)
        except Exception:
            _index_release()  # pool shut down under us (interpreter exit)
            raise

    def index_projection_stats(self) -> dict[str, int | str | bool]:
        """Return honest process-local projection state for the operator UI.

        ``idle`` means no queue work is active; it does not verify all remote
        RAGFlow documents. ``degraded`` is sticky for this process after a
        failed or dropped projection. ``disabled`` means this repo has no
        configured RAGFlow index.
        """
        stats: dict[str, int | str | bool] = _index_projection_stats()
        stats["enabled"] = self._index_live()
        if not stats["enabled"]:
            stats["status"] = "disabled"
        elif stats["failed"] or stats["dropped"]:
            stats["status"] = "degraded"
        elif stats["pending"]:
            stats["status"] = "busy"
        elif not stats["succeeded"]:
            stats["status"] = "unknown"
        else:
            # Idle means no work is queued; it does not assert that an external
            # index is globally healthy or that every document is searchable.
            stats["status"] = "idle"
        return stats
