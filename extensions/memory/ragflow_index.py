"""Thin RAGFlow client for the agents_memory wedge.

Provides :class:`RagflowIndex` — a tenant-scoped, never-raising wrapper over the
RAGFlow REST API (via its Python SDK or plain httpx fallback).  When
``RAGFLOW_API_KEY`` is unset the class degrades to a no-op singleton so that
callers never need to branch on environment configuration.
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SDK / httpx import dance — keep dependencies minimal
# ---------------------------------------------------------------------------

_SDK_AVAILABLE = False

try:
    from ragflow_sdk import RAGFlow  # type: ignore[import-untyped]

    _SDK_AVAILABLE = True
except Exception:
    pass

_httpx: Any | None = None

try:
    import httpx  # type: ignore[import-untyped]

    _httpx = httpx
except Exception:
    pass


# ---------------------------------------------------------------------------
# No-op implementation (returned when RAGFLOW_API_KEY is absent)
# ---------------------------------------------------------------------------

class _NoOpRagflowIndex:
    """Degraded index that logs at debug and returns safe empty values."""

    is_noop = True

    def ensure_dataset(self, tenant: str) -> None:
        logger.debug("NoOpRagflowIndex.ensure_dataset(%r) — skipped", tenant)
        return None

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

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict[str, Any] | None = None,
    ) -> None:
        logger.debug("NoOpRagflowIndex.upsert_memory(%r, %r) — skipped", tenant, event_id)
        return None

    def delete_memory(self, tenant: str, event_id: str) -> None:
        logger.debug("NoOpRagflowIndex.delete_memory(%r, %r) — skipped", tenant, event_id)
        return None

    def rebuild_from_events(self, repo: Any, tenant: str) -> None:
        raise NotImplementedError("rebuild_from_events is not supported in no-op mode")


# ---------------------------------------------------------------------------
# Real implementation
# ---------------------------------------------------------------------------

class RagflowIndex:
    """Tenant-scoped RAGFlow index client.

    All real methods catch exceptions, log them, and return degraded / empty
    results — they never raise to the caller.
    """

    is_noop = False

    def __init__(
        self,
        api_key: str,
        base_url: str,
        dataset_prefix: str = "agent-memory",
        embedding_model: str = "openai/text-embedding-3-small",
        chunk_method: str = "one",
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._dataset_prefix = dataset_prefix
        self._embedding_model = embedding_model
        self._chunk_method = chunk_method
        self._client: Any | None = None
        self._datasets: dict[str, str] = {}  # tenant -> dataset_id cache

        if _SDK_AVAILABLE:
            try:
                self._client = RAGFlow(api_key, self._base_url)
            except Exception as exc:
                logger.warning("RAGFlow SDK init failed: %s", exc)
                self._client = None
        elif _httpx is not None:
            self._client = _httpx.Client(
                base_url=f"{self._base_url}/api/v1",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=30.0,
            )
        else:
            logger.warning(
                "Neither ragflow_sdk nor httpx available; RagflowIndex will degrade to no-op behaviour"
            )

    # -- class construction ---------------------------------------------------

    @classmethod
    def from_env(cls) -> "RagflowIndex | _NoOpRagflowIndex":
        """Build from environment.

        * ``RAGFLOW_API_KEY``   — required for a real instance.
        * ``RAGFLOW_BASE_URL``  — default ``http://127.0.0.1:9380``.
        * ``RAGFLOW_DATASET_PREFIX`` — default ``agent-memory``.

        If the API key is absent a no-op instance is returned.
        """
        api_key = os.getenv("RAGFLOW_API_KEY")
        if not api_key:
            return _NoOpRagflowIndex()

        base_url = os.getenv("RAGFLOW_BASE_URL", os.getenv("RAGFLOW_API_URL", "http://localhost:9380"))
        dataset_prefix = os.getenv("RAGFLOW_DATASET_PREFIX", "agent-memory")
        return cls(
            api_key=api_key,
            base_url=base_url,
            dataset_prefix=dataset_prefix,
        )

    # -- internal helpers -----------------------------------------------------

    def _dataset_name(self, tenant: str) -> str:
        return f"{self._dataset_prefix}::{tenant}"

    def _using_sdk(self) -> bool:
        return _SDK_AVAILABLE and self._client is not None and hasattr(self._client, "create_dataset")

    def _using_httpx(self) -> bool:
        return _httpx is not None and self._client is not None and hasattr(self._client, "post")

    # -- dataset lifecycle ----------------------------------------------------

    def ensure_dataset(self, tenant: str) -> str | None:
        """Idempotently create / fetch the dataset for *tenant*.

        Returns the dataset id, or ``None`` on degradation.
        """
        if tenant in self._datasets:
            return self._datasets[tenant]

        name = self._dataset_name(tenant)

        try:
            if self._using_sdk():
                # type: ignore[union-attr]
                ds = self._client.get_dataset(name=name)
                ds_id = ds.id
            elif self._using_httpx():
                ds_id = self._ensure_dataset_httpx(name)
            else:
                return None

            self._datasets[tenant] = ds_id
            return ds_id
        except Exception as exc:
            logger.warning("ensure_dataset(%r) failed: %s", tenant, exc)
            return None

    def _ensure_dataset_httpx(self, name: str) -> str:
        """List-or-create via raw REST."""
        assert self._client is not None
        # 1. Try to find existing by name
        resp = self._client.get("/datasets", params={"name": name})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") == 0 and data.get("data"):
            return data["data"][0]["id"]
        # 2. Create — omit embedding_model so RAGFlow falls back to the tenant
        # default.  This avoids the <model_name>@<provider> validation that
        # rejects bare identifiers like "openai/text-embedding-3-small".
        payload = {
            "name": name,
            "chunk_method": self._chunk_method,
            "permission": "me",
        }
        resp = self._client.post("/datasets", json=payload)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") == 0:
            return data["data"]["id"]
        raise RuntimeError(data.get("message", "dataset creation failed"))

    # -- search ---------------------------------------------------------------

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

        ds_id = self._datasets.get(tenant) or self.ensure_dataset(tenant)
        if ds_id is None:
            logger.debug("search(%r): no dataset available — degrading to empty", tenant)
            return []

        # Merge mandatory wedge_tenant filter; reject caller override.
        merged_meta: dict[str, Any] = {"wedge_tenant": tenant}
        if metadata_condition:
            if "wedge_tenant" in metadata_condition:
                raise ValueError("caller may not override wedge_tenant in metadata_condition")
            merged_meta.update(metadata_condition)

        try:
            if self._using_sdk():
                chunks = self._client.retrieve(
                    dataset_ids=[ds_id],
                    question=question,
                    page_size=top_k,
                    similarity_threshold=threshold,
                    metadata_condition=merged_meta,
                )
                return [
                    {
                        "content": getattr(c, "content", ""),
                        "score": getattr(c, "similarity", 0.0),
                        "document_id": getattr(c, "document_id", ""),
                        "dataset_id": getattr(c, "dataset_id", ds_id),
                    }
                    for c in chunks
                ]
            elif self._using_httpx():
                return self._search_httpx(
                    ds_id, question, top_k, threshold, merged_meta
                )
            else:
                return []
        except Exception as exc:
            logger.warning("search(%r, %r) failed: %s", tenant, question, exc)
            return []

    def _search_httpx(
        self,
        ds_id: str,
        question: str,
        top_k: int,
        threshold: float,
        metadata_condition: dict[str, Any],
    ) -> list[dict[str, Any]]:
        assert self._client is not None
        # Convert flat metadata_condition to RAGFlow conditions format
        conditions = [
            {"name": k, "value": str(v), "comparison_operator": "eq"}
            for k, v in metadata_condition.items()
        ]
        payload = {
            "dataset_ids": [ds_id],
            "question": question,
            "page_size": top_k,
            "similarity_threshold": threshold,
            "metadata_condition": {"conditions": conditions},
        }
        resp = self._client.post("/retrieval", json=payload)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(data.get("message", "retrieval failed"))
        chunks = data.get("data", {}).get("chunks", [])
        return [
            {
                "content": c.get("content", ""),
                "score": c.get("similarity", 0.0),
                "document_id": c.get("document_id", ""),
                "dataset_id": c.get("dataset_id", ds_id),
            }
            for c in chunks
        ]

    # -- upsert ----------------------------------------------------------------

    def upsert_memory(
        self,
        tenant: str,
        event_id: str,
        text: str,
        meta_fields: dict[str, Any] | None = None,
    ) -> bool:
        """Store (or overwrite) a memory document keyed by *event_id*.

        Returns ``True`` on apparent success, ``False`` on degradation.
        """
        ds_id = self._datasets.get(tenant) or self.ensure_dataset(tenant)
        if ds_id is None:
            logger.debug("upsert_memory(%r, %r): no dataset — degrading", tenant, event_id)
            return False

        meta = dict(meta_fields) if meta_fields else {}
        meta.setdefault("wedge_tenant", tenant)
        meta.setdefault("event_id", event_id)

        try:
            if self._using_sdk():
                return self._upsert_memory_sdk(ds_id, event_id, text, meta)
            elif self._using_httpx():
                return self._upsert_memory_httpx(ds_id, event_id, text, meta)
            else:
                return False
        except Exception as exc:
            logger.warning("upsert_memory(%r, %r) failed: %s", tenant, event_id, exc)
            return False

    def _upsert_memory_sdk(
        self, ds_id: str, event_id: str, text: str, meta: dict[str, Any]
    ) -> bool:
        """Upload a single-document "memory" via the SDK."""
        # type: ignore[union-attr]
        ds = self._client.get_dataset(id=ds_id)
        # Build an in-memory file-like blob
        import io

        blob = io.BytesIO(text.encode("utf-8"))
        doc_list = [{"display_name": f"{event_id}.txt", "blob": blob}]
        docs = ds.upload_documents(doc_list)
        if not docs:
            return False
        # Set meta_fields on the uploaded document
        for d in docs:
            try:
                d.update_meta_fields(meta)
            except Exception:
                pass
        # Parse so chunks are created
        doc_ids = [d.id for d in docs]
        ds.parse_documents(doc_ids)
        return True

    def _upsert_memory_httpx(
        self, ds_id: str, event_id: str, text: str, meta: dict[str, Any]
    ) -> bool:
        """Upload a single-document "memory" via raw REST."""
        assert self._client is not None
        import io
        import time

        # First, check if a document with this event_id already exists and delete it
        self._delete_memory_httpx(ds_id, event_id)

        blob = io.BytesIO(text.encode("utf-8"))
        files = {"file": (f"{event_id}.txt", blob, "text/plain")}
        resp = self._client.post(f"/datasets/{ds_id}/documents", files=files)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(data.get("message", "document upload failed"))
        doc_list = data.get("data", [])
        if not doc_list:
            return False
        doc_id = doc_list[0]["id"]

        # Set meta_fields on the uploaded document
        resp_meta = self._client.put(
            f"/datasets/{ds_id}/documents/{doc_id}", json={"meta_fields": meta}
        )
        resp_meta.raise_for_status()

        # Poll for parsing completion (up to 30s) so search works immediately
        for _ in range(60):
            resp_status = self._client.get(f"/datasets/{ds_id}/documents", params={"id": doc_id})
            if resp_status.status_code == 200:
                status_data = resp_status.json()
                if status_data.get("code") == 0:
                    docs = status_data.get("data", {}).get("docs", [])
                    if docs and docs[0].get("run") == "DONE":
                        return True
            time.sleep(0.5)

        # Parsing didn't finish in time — still return True because it will
        # eventually complete asynchronously.
        return True

    # -- delete ----------------------------------------------------------------

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        """Remove the embedded copy of a memory document.

        Returns ``True`` on apparent success, ``False`` on degradation.
        """
        ds_id = self._datasets.get(tenant) or self.ensure_dataset(tenant)
        if ds_id is None:
            logger.debug("delete_memory(%r, %r): no dataset — degrading", tenant, event_id)
            return False

        try:
            if self._using_sdk():
                return self._delete_memory_sdk(ds_id, event_id)
            elif self._using_httpx():
                return self._delete_memory_httpx(ds_id, event_id)
            else:
                return False
        except Exception as exc:
            logger.warning("delete_memory(%r, %r) failed: %s", tenant, event_id, exc)
            return False

    def _delete_memory_sdk(self, ds_id: str, event_id: str) -> bool:
        # type: ignore[union-attr]
        ds = self._client.get_dataset(id=ds_id)
        docs = ds.list_documents(name=f"{event_id}.txt")
        if not docs:
            return True  # already gone
        ds.delete_documents(ids=[d.id for d in docs])
        return True

    def _delete_memory_httpx(self, ds_id: str, event_id: str) -> bool:
        assert self._client is not None
        # Find doc by name — the endpoint returns an error when the name
        # doesn't exist, so we treat that as "already gone".
        resp = self._client.get(
            f"/datasets/{ds_id}/documents", params={"name": f"{event_id}.txt"}
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("code") != 0:
                # RAGFlow returns an error when the document doesn't exist
                msg = data.get("message", "")
                if "don't own" in msg or "not own" in msg:
                    return True  # already gone
                raise RuntimeError(msg or "list documents failed")
            docs = data.get("data", {}).get("docs", [])
            if not docs:
                return True  # already gone
            doc_ids = [d["id"] for d in docs]
            resp2 = self._client.request(
                "DELETE", f"/datasets/{ds_id}/documents", json={"ids": doc_ids}
            )
            resp2.raise_for_status()
            data2 = resp2.json()
            if data2.get("code") != 0:
                raise RuntimeError(data2.get("message", "delete documents failed"))
            return True
        # Non-200 response — treat as already gone
        return True

    # -- rebuild ---------------------------------------------------------------

    def rebuild_from_events(self, repo: Any, tenant: str) -> None:
        """Rebuild the vector index from the event-sourced store.

        .. deprecated::
            Not yet implemented — raises :class:`NotImplementedError`.
        """
        raise NotImplementedError("rebuild_from_events is not yet implemented")
