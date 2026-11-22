"""Memory copies in RAGFlow: search, upsert and delete for :class:`RagflowIndex` (split out).

A mixin over the index's ``_client`` and ``_resolve_dataset``; every call degrades to an empty
result or ``False`` instead of failing the authoritative Postgres write.
"""

from __future__ import annotations

import io
import logging
import time
from typing import Any

logger = logging.getLogger("agents_memory.memory.ragflow_index")  # the index's log name, unchanged


class MemoryOps:
    """Memory-copy operations of :class:`RagflowIndex`."""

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

        Searches the scope's hidden memory dataset; a scope with none returns
        ``[]`` without a call (a search never creates one). Raises
        ``RuntimeError`` or ``httpx.HTTPError`` when retrieval fails, so an
        outage is never an empty result.
        """
        if not tenant:
            raise ValueError("tenant is required")

        ds_id = self._resolve_dataset(tenant, purpose="memory", create=False)
        if ds_id is None:
            return []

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
        ds_id = self._resolve_dataset(tenant, purpose="memory", create=True)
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

        Purges ``<event_id>.txt`` from the memory dataset and from the
        documents dataset, where projections lived before 0.1.3. ``True`` only
        when both deletes succeed or find nothing; ``False`` on degradation.
        """
        try:
            for purpose in ("memory", "documents"):
                ds_id = self._resolve_dataset(tenant, purpose=purpose, create=False, strict=True)
                if ds_id is not None:
                    self._delete_memory_httpx(ds_id, event_id)
            return True
        except Exception as exc:
            logger.warning("delete_memory(%r, %r) failed: %s", tenant, event_id, exc)
            return False

    def _delete_memory_httpx(self, ds_id: str, event_id: str) -> bool:
        # Find doc by name. Only "not found" counts as already gone (RAGFlow answers an unknown
        # name with "You don't own the document"); any HTTP error raises, so the caller retries.
        resp = self._client.get(f"/datasets/{ds_id}/documents", params={"name": f"{event_id}.txt"})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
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
