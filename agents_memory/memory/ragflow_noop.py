"""No-op RAGFlow index, returned by ``RagflowIndex.from_env()`` when
``RAGFLOW_API_KEY`` is unset so callers never branch on configuration."""

from __future__ import annotations

import logging
from typing import Any

# Keeps the original logger name so caplog filters and log routing are unchanged.
logger = logging.getLogger("agents_memory.memory.ragflow_index")


class _NoOpRagflowIndex:
    """Degraded index that logs at debug and returns safe empty values."""

    is_noop = True

    def ensure_dataset(self, tenant: str) -> None:
        logger.debug("NoOpRagflowIndex.ensure_dataset(%r) — skipped", tenant)

    def find_dataset(self, tenant: str) -> None:
        """Read-only dataset lookup; the no-op index has no bound datasets."""
        logger.debug("NoOpRagflowIndex.find_dataset(%r) — skipped", tenant)

    def search(
        self,
        tenant: str,
        question: str,
        top_k: int = 3,
        threshold: float = 0.0,
        metadata_condition: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Search the tenant's dataset for chunks matching *question*.

        *tenant* is a **required positional** argument; if missing or empty a
        :class:`ValueError` is raised.  The caller may not override the
        internally-injected ``wedge_tenant`` metadata filter.
        """
        if not tenant:
            raise ValueError("tenant is required")
        logger.debug("NoOpRagflowIndex.search(%r, %r) — skipped", tenant, question)
        return []

    def search_corpus(
        self, tenant: str, question: str, top_k: int = 5, **kwargs: Any
    ) -> dict[str, Any]:
        if not tenant:
            raise ValueError("tenant is required")
        return {
            "degraded": True,
            "reason": "ragflow_index_not_configured",
            "results": [],
            "warnings": [],
        }

    def create_documents_dataset(self, workspace_id: str, key: str) -> None:
        logger.debug("NoOpRagflowIndex.create_documents_dataset(%r) — skipped", workspace_id)

    def delete_named_dataset(self, workspace_id: str, dataset_id: str, **kwargs: Any) -> bool:
        logger.debug("NoOpRagflowIndex.delete_named_dataset(%r) — skipped", workspace_id)
        return False

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict[str, Any] | None = None,
    ) -> bool:
        logger.debug("NoOpRagflowIndex.upsert_memory(%r, %r) — skipped", tenant, event_id)
        return False

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        logger.debug("NoOpRagflowIndex.delete_memory(%r, %r) — skipped", tenant, event_id)
        return False

    def upload_document(
        self, dataset_id: str, filename: str, content: bytes
    ) -> dict[str, Any] | None:
        logger.debug("NoOpRagflowIndex.upload_document(%r, %r) — skipped", dataset_id, filename)
        return None

    def parse_document(
        self, dataset_id: str, document_id: str, **kwargs: Any
    ) -> dict[str, Any] | None:
        logger.debug("NoOpRagflowIndex.parse_document(%r, %r) — skipped", dataset_id, document_id)
        return None

    def list_documents(self, dataset_id: str, **kwargs: Any) -> dict[str, Any] | None:
        logger.debug("NoOpRagflowIndex.list_documents(%r) — skipped", dataset_id)
        return None

    def document_exists(self, dataset_id: str, document_id: str) -> None:
        logger.debug("NoOpRagflowIndex.document_exists(%r, %r) — skipped", dataset_id, document_id)

    def list_corpus_documents(self, tenant: str, **kwargs: Any) -> dict[str, Any] | None:
        logger.debug("NoOpRagflowIndex.list_corpus_documents(%r) — skipped", tenant)
        return None

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        logger.debug(
            "NoOpRagflowIndex.delete_corpus_document(%r, %r) — skipped", dataset_id, document_id
        )
        return False
