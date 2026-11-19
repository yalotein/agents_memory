"""Thin RAGFlow client for the agents_memory wedge.

Provides :class:`RagflowIndex` — a tenant-scoped wrapper over the RAGFlow REST
API through one ``httpx.Client``.  When ``RAGFLOW_API_KEY`` is unset
``from_env`` returns the no-op index so that callers never need to branch on
environment configuration.  Corpus document operations live in
:mod:`extensions.memory.ragflow_documents`.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import time
from typing import Any

import httpx

from .ragflow_documents import DocumentOps
from .ragflow_noop import _NoOpRagflowIndex

__all__ = ["RagflowIndex", "_NoOpRagflowIndex"]

logger = logging.getLogger(__name__)


class RagflowIndex(DocumentOps):
    """Tenant-scoped RAGFlow index client.

    ``search`` raises on transport or RAGFlow errors (the repo maps that to a
    degraded envelope).  Every other method catches exceptions, logs them, and
    returns degraded / empty results — it never raises to the caller.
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
        self._datasets: dict[str, str] = {}  # tenant -> dataset_id cache
        # Single-flight guard for ensure_dataset: projection runs on a thread
        # pool (_INDEX_WORKERS), and two workers racing the lookup-or-create
        # both created — RAGFlow deduplicates the name to "<name>(1)" and
        # exact-name lookups then silently split reads/writes across datasets.
        self._datasets_lock = threading.Lock()

        self._client: httpx.Client = httpx.Client(
            base_url=f"{self._base_url}/api/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    # -- class construction ---------------------------------------------------

    @classmethod
    def from_env(cls) -> RagflowIndex | _NoOpRagflowIndex:
        """Build from environment.

        * ``RAGFLOW_API_KEY``   — required for a real instance.
        * ``RAGFLOW_BASE_URL``  — default ``http://127.0.0.1:9380``.
        * ``RAGFLOW_DATASET_PREFIX`` — default ``agent-memory``.

        If the API key is absent a no-op instance is returned.
        """
        api_key = os.getenv("RAGFLOW_API_KEY")
        if not api_key:
            return _NoOpRagflowIndex()

        base_url = os.getenv(
            "RAGFLOW_BASE_URL", os.getenv("RAGFLOW_API_URL", "http://localhost:9380")
        )
        dataset_prefix = os.getenv("RAGFLOW_DATASET_PREFIX", "agent-memory")
        return cls(
            api_key=api_key,
            base_url=base_url,
            dataset_prefix=dataset_prefix,
        )

    # -- internal helpers -----------------------------------------------------

    def _dataset_name(self, tenant: str) -> str:
        return f"{self._dataset_prefix}::{tenant}"

    # -- dataset lifecycle ----------------------------------------------------

    def ensure_dataset(self, tenant: str) -> str | None:
        """Idempotently create / fetch the dataset for *tenant*.

        Returns the dataset id, or ``None`` on degradation.
        """
        if tenant in self._datasets:
            return self._datasets[tenant]

        with self._datasets_lock:
            if tenant in self._datasets:  # another worker won the create race
                return self._datasets[tenant]

            name = self._dataset_name(tenant)

            try:
                ds_id = self._ensure_dataset_httpx(name)
                self._datasets[tenant] = ds_id
                return ds_id
            except Exception as exc:
                logger.warning("ensure_dataset(%r) failed: %s", tenant, exc)
                return None

    def find_dataset(self, tenant: str) -> str | None:
        """Look up the dataset bound to *tenant* without creating one.

        Workspace-directory reads must not provision an empty dataset as a side
        effect. Existing cached bindings are safe to return; uncached bindings
        are resolved by the deterministic dataset name and cached only if found.
        """
        if not tenant:
            return None
        cached = self._datasets.get(tenant)
        if cached:
            return cached
        name = self._dataset_name(tenant)
        try:
            ds_id = self._find_dataset_httpx(name)
            if ds_id:
                self._datasets[tenant] = str(ds_id)
                return str(ds_id)
        except Exception as exc:
            logger.warning("find_dataset(%r) failed: %s", tenant, exc)
        return None

    def _ensure_dataset_httpx(self, name: str) -> str:
        """List-or-create via raw REST."""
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

        Each hit is a dict with ``content``, ``score``, ``document_id``,
        ``dataset_id`` and ``metadata`` — the uploading document's
        ``meta_fields`` (RAGFlow ``include_metadata`` enrichment).  Wedge
        writes upload ``wedge_tenant``, ``event_id``, ``namespace`` and
        ``thread_id`` with every memory, so a hit traces back to its scope:
        ``namespace == "investigation"`` means ``metadata["thread_id"]`` IS
        the investigation id.  Hits for documents without metadata carry
        ``metadata: {}``.

        Raises ``RuntimeError`` or ``httpx.HTTPError`` when the dataset cannot
        be resolved or retrieval fails, so an outage is never an empty result.
        """
        if not tenant:
            raise ValueError("tenant is required")

        ds_id = self._datasets.get(tenant) or self.ensure_dataset(tenant)
        if ds_id is None:
            raise RuntimeError("RAGFlow dataset unavailable")

        # Merge mandatory wedge_tenant filter; reject caller override.
        merged_meta: dict[str, Any] = {"wedge_tenant": tenant}
        if metadata_condition:
            if "wedge_tenant" in metadata_condition:
                raise ValueError("caller may not override wedge_tenant in metadata_condition")
            merged_meta.update(metadata_condition)

        return self._search_httpx(ds_id, question, top_k, threshold, merged_meta)

    def _search_httpx(
        self,
        ds_id: str,
        question: str,
        top_k: int,
        threshold: float,
        metadata_condition: dict[str, Any],
    ) -> list[dict[str, Any]]:
        # Convert flat metadata_condition to RAGFlow conditions format.
        # NOTE: this vendored RAGFlow (v0.27.2 generation) understands "=" /
        # "≠" / "contains" etc. via convert_conditions; the legacy "eq" alias
        # is NOT normalized and would silently filter out every chunk.
        conditions = [
            {"name": k, "value": str(v), "comparison_operator": "="}
            for k, v in metadata_condition.items()
        ]
        payload = {
            "dataset_ids": [ds_id],
            "question": question,
            "page_size": top_k,
            "similarity_threshold": threshold,
            "metadata_condition": {"conditions": conditions},
            # Ask RAGFlow to attach each chunk's document meta_fields as
            # ``document_metadata`` (vendored v0.27.2 retrieval endpoint) so
            # hits carry the scope metadata (namespace/thread_id/event_id)
            # the wedge uploads at upsert time.
            "include_metadata": True,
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
                "metadata": c.get("document_metadata") or {},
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
            return self._upsert_memory_httpx(ds_id, event_id, text, meta)
        except Exception as exc:
            logger.warning("upsert_memory(%r, %r) failed: %s", tenant, event_id, exc)
            return False

    def _upsert_memory_httpx(
        self, ds_id: str, event_id: str, text: str, meta: dict[str, Any]
    ) -> bool:
        """Upload a single-document "memory" via raw REST."""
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
        meta_data = resp_meta.json()
        if meta_data.get("code") != 0:
            raise RuntimeError(meta_data.get("message", "set meta_fields failed"))

        # Trigger parsing. Without this POST the document stays UNSTART and the
        # poll below never sees DONE — the SDK path calls parse_documents, and
        # the httpx path must invoke the parse endpoint explicitly.
        resp_parse = self._client.post(
            f"/datasets/{ds_id}/documents/parse", json={"document_ids": [doc_id]}
        )
        resp_parse.raise_for_status()
        parse_data = resp_parse.json()
        if parse_data.get("code") != 0:
            raise RuntimeError(parse_data.get("message", "parse trigger failed"))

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

        # Parsing did not reach a verified terminal success state before the
        # bounded wait expired; do not report this projection as successful.
        return False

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
            return self._delete_memory_httpx(ds_id, event_id)
        except Exception as exc:
            logger.warning("delete_memory(%r, %r) failed: %s", tenant, event_id, exc)
            return False

    def _delete_memory_httpx(self, ds_id: str, event_id: str) -> bool:
        # Find doc by name — the endpoint returns an error when the name
        # doesn't exist, so we treat that as "already gone".
        resp = self._client.get(f"/datasets/{ds_id}/documents", params={"name": f"{event_id}.txt"})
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
