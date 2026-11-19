"""Corpus/index seam: semantic search and the corpus dataset id."""

from __future__ import annotations

import logging
from typing import Any

# Keeps the original logger name so caplog filters and log routing are unchanged.
logger = logging.getLogger("extensions.memory.repo")


class _Documents:
    """Corpus/index seam."""

    def search_index(
        self,
        tenant: str,
        question: str,
        *,
        top_k: int = 3,
        threshold: float = 0.0,
    ) -> dict[str, Any]:
        """Search the derived RAGFlow memory index for *tenant*.

        Returns a dict with ``results`` (list) and an honest ``degraded`` flag
        when no index is configured or RAGFlow is unreachable.  The tenant filter
        is structurally enforced by the index client.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        try:
            results = self._index.search(tenant, question, top_k=top_k, threshold=threshold)
            return {"degraded": False, "results": results}
        except Exception as exc:
            logger.warning("search_index failed for tenant %r: %s", tenant, exc)
            return {"degraded": True, "reason": "ragflow_search_failed", "results": []}

    def search_corpus(self, tenant: str, question: str, *, top_k: int = 5) -> dict[str, Any]:
        """Retrieve document passages from the tenant-bound RAGFlow dataset.

        Unlike :meth:`search_index`, this does not apply the memory projection
        metadata filter, because uploaded corpus documents do not carry it.
        Tenant isolation comes from resolving the dataset server-side.
        """
        if self._index is None or getattr(self._index, "is_noop", False):
            return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}
        try:
            return self._index.search_corpus(tenant, question, top_k=top_k)
        except Exception as exc:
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
            return self._index.ensure_dataset(tenant)
        except Exception as exc:
            logger.warning("corpus dataset resolution failed: %s", type(exc).__name__)
            return None
