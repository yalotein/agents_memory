"""Corpus/index seam: semantic search and the corpus dataset id."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from . import scope_datasets
from .errors import MemoryErrorCode
from .ragflow_index import acting, scoped

# Keeps the original logger name so caplog filters and log routing are unchanged.
logger = logging.getLogger("agents_memory.memory.repo")


class _Documents:
    """Corpus/index seam."""

    def search_index(
        self,
        tenant: str,
        question: str,
        *,
        top_k: int = 3,
        threshold: float = 0.0,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Search the derived RAGFlow memory index for *tenant*.

        Returns a dict with ``results`` (list) and an honest ``degraded`` flag
        when no index is configured or RAGFlow is unreachable.  The tenant filter
        is structurally enforced by the index client.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        try:
            results = acting(self._index, user).search(
                tenant, question, top_k=top_k, threshold=threshold
            )
            return {"degraded": False, "results": results}
        except Exception as exc:
            logger.warning("search_index failed for tenant %r: %s", tenant, exc)
            return {"degraded": True, "reason": "ragflow_search_failed", "results": []}

    def search_corpus(
        self,
        tenant: str,
        question: str,
        *,
        top_k: int = 5,
        dataset_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve document passages from the tenant's RAGFlow datasets.

        Unlike :meth:`search_index`, this does not apply the memory projection
        metadata filter, because uploaded corpus documents do not carry it.
        Tenant isolation comes from resolving the dataset server-side:
        ``dataset_ids`` must come from :meth:`visible_dataset_ids`; ``None`` is the default dataset.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        narrow = {
            k: v
            for k, v in (("dataset_ids", dataset_ids), ("document_ids", document_ids))
            if v is not None
        }
        try:
            return scoped(self._index, tenant, write=False, user=user).search_corpus(
                tenant, question, top_k=top_k, **narrow
            )
        except Exception as exc:
            if getattr(exc, "code", None) == MemoryErrorCode.WORKSPACE_PREPARING:
                return {"degraded": True, "reason": "workspace_preparing", "results": []}
            logger.warning("search_corpus failed for tenant %r: %s", tenant, type(exc).__name__)
            return {"degraded": True, "reason": "ragflow_corpus_retrieval_failed", "results": []}

    def corpus_dataset_id(self, tenant: str) -> str | None:
        """Resolve the dataset id bound to ``tenant`` for restricted integrations.

        This deliberately exposes no caller-supplied dataset override. The
        index remains the only authority for tenant-to-dataset binding.
        """
        if not tenant:
            raise ValueError("tenant is required")
        if self._index is None or getattr(self._index, "is_noop", False):
            return None
        try:
            return scoped(self._index, tenant, write=False).ensure_dataset(tenant)
        except Exception as exc:
            logger.warning("corpus dataset resolution failed: %s", type(exc).__name__)
            return None

    # Binding reads run in the workspace's own context. A personal workspace is its own user;
    # a team workspace needs the caller's ``user`` or it fails closed once RLS is on.
    def bound_dataset_id(
        self, scope_id: str, purpose: str = "documents", *, user: str | None = None
    ) -> str | None:
        """Return the RAGFlow dataset id bound to ``scope_id`` (0012), or ``None``."""
        with self._connect(tenant=scope_id, user=user or scope_id) as conn:
            return scope_datasets.bound_dataset_id(conn, scope_id, purpose)

    def bind_dataset(
        self, scope_id: str, dataset_id: str, purpose: str = "documents", *, user: str | None = None
    ) -> None:
        """Bind ``dataset_id`` to ``scope_id``; the first writer wins on either key."""
        with self._begin(tenant=scope_id, user=user or scope_id) as conn:
            scope_datasets.bind_dataset(conn, scope_id, dataset_id, purpose)

    def workspace_datasets(
        self, workspace_ids: Sequence[str], *, user: str | None = None
    ) -> list[dict]:
        """Every documents dataset of ``workspace_ids`` (0017), the default first per workspace."""
        rows: list[dict] = []
        for ws in sorted(set(workspace_ids)):  # one context per workspace
            with self._connect(tenant=ws, user=user or ws) as conn:
                rows += scope_datasets.list_workspace_datasets(conn, [ws])
        return rows

    def visible_dataset_ids(self, workspace_id: str, *, user: str | None = None) -> list[str]:
        """Ids of every documents dataset of ``workspace_id``, the default first; never creates."""
        return [row["dataset_id"] for row in self.workspace_datasets([workspace_id], user=user)]

    def workspace_dataset(
        self, workspace_id: str, dataset_id: str, *, user: str | None = None
    ) -> dict | None:
        """The documents dataset ``dataset_id`` of ``workspace_id``, or ``None``."""
        with self._connect(tenant=workspace_id, user=user or workspace_id) as conn:
            return scope_datasets.get_workspace_dataset(conn, workspace_id, dataset_id)
