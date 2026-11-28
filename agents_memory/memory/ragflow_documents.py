"""Corpus document operations of :class:`RagflowIndex` (thin ``/api/v1`` wrappers).

``DocumentOps`` is a mixin: it uses the core's ``_client`` (an
``httpx.Client`` rooted at ``<base>/api/v1``), ``ensure_dataset`` and
``find_dataset``. Every method
keeps the never-raise contract: ``None``/``False`` or a degraded envelope
means RAGFlow failed.
"""

from __future__ import annotations

import io
import logging
import time
from typing import Any

from .ragflow_datasets import DatasetOps, _RetrievalError

# Keeps the original logger name so caplog filters and log routing are unchanged.
logger = logging.getLogger("agents_memory.memory.ragflow_index")


class DocumentOps(DatasetOps):
    """Corpus retrieval, upload -> parse -> list, and the retention seam."""

    def search_corpus(
        self,
        tenant: str,
        question: str,
        top_k: int = 5,
        *,
        dataset_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Retrieve corpus passages from the server-resolved datasets of ``tenant``.

        ``dataset_ids=None`` means the workspace's default dataset; ``[]`` means none (no
        call). Callers pass only ids resolved from the workspace's own rows. Memory chunks
        (``wedge_tenant``/``event_id`` metadata) are dropped. Datasets whose embedding models
        differ are searched one by one and merged by similarity (``MIXED_EMBEDDINGS``).
        """
        if not tenant:
            raise ValueError("tenant is required")
        if dataset_ids is None:
            ds_id = self.find_dataset(tenant)  # a search never creates a dataset
            if ds_id is None:
                return {
                    "degraded": True,
                    "reason": "ragflow_dataset_unavailable",
                    "results": [],
                    "warnings": [],
                }
            dataset_ids = [ds_id]
        if not dataset_ids:
            return {"degraded": False, "results": [], "warnings": []}
        limit = max(1, min(int(top_k), 20))
        body = {
            # RAGFlow restricts document ids to the server-resolved datasets.
            **({"document_ids": list(document_ids)} if document_ids else {}),
            "question": question,
            "page_size": limit,
            "similarity_threshold": 0.0,
            "include_metadata": True,
        }
        try:
            try:
                chunks, warnings = self._retrieve(body, dataset_ids)
            except _RetrievalError as err:
                # RAGFlow reports a healthy empty dataset as code 102 "No chunk found"; that is
                # an empty corpus only once the documents endpoint confirms no documents.
                payload = err.payload
                if not (
                    payload.get("code") == 102
                    and "no chunk found" in str(payload.get("message", "")).lower()
                    and all(self._dataset_is_empty(ds) for ds in dataset_ids)
                ):
                    raise
                return {"degraded": False, "results": [], "warnings": []}
            results = [
                {
                    "source_ref": chunk.get("document_keyword") or chunk.get("docnm_kwd") or "",
                    "document_id": chunk.get("document_id") or chunk.get("doc_id") or "",
                    "dataset_id": chunk.get("dataset_id") or chunk.get("kb_id") or dataset_ids[0],
                    "content": (chunk.get("content") or "")[:4000],
                    "score": chunk.get("similarity", 0.0),
                }
                for chunk in chunks
                # Legacy projections stay in document datasets until move_projections runs.
                if not (chunk.get("document_metadata") or {}).get("wedge_tenant")
                and not (chunk.get("document_metadata") or {}).get("event_id")
            ][:limit]
            return {"degraded": False, "results": results, "warnings": warnings}
        except Exception as exc:
            logger.warning("search_corpus(%r) failed: %s", tenant, type(exc).__name__)
            return {
                "degraded": True,
                "reason": "ragflow_corpus_retrieval_failed",
                "results": [],
                "warnings": [],
            }

    def _dataset_is_empty(self, ds_id: str) -> bool:
        documents = self._client.get(
            f"/datasets/{ds_id}/documents", params={"page": 1, "page_size": 1}
        )
        documents.raise_for_status()
        payload = documents.json()
        data = payload.get("data") or {}
        return payload.get("code") == 0 and data.get("total") == 0 and not data.get("docs")

    # -- corpus file ingest (thin /api/v1 wrappers) ----------------------------
    #
    # These power the MCP corpus tools (option (b) of
    # docs/issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md): an
    # agent-facing upload -> parse -> chunks path over the plain REST surface,
    # without resurrecting the deleted SDK-tool server.

    _TERMINAL_RUNS = frozenset({"DONE", "FAIL", "CANCEL"})

    def upload_document(
        self, dataset_id: str, filename: str, content: bytes
    ) -> dict[str, Any] | None:
        """Upload *content* as a new document named *filename* in *dataset_id*.

        Deliberately does NOT parse: upload -> parse -> chunks are separate
        explicit steps (:meth:`parse_document` triggers the parse task).
        Returns the normalized document descriptor, or ``None`` on degradation.
        """
        try:
            blob = io.BytesIO(content)
            files = {"file": (filename, blob, "application/octet-stream")}
            resp = self._client.post(f"/datasets/{dataset_id}/documents", files=files)
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(data.get("message", "document upload failed"))
            doc_list = data.get("data") or []
            if not doc_list:
                return None
            doc = doc_list[0]
            return {
                "document_id": doc.get("id", ""),
                "name": doc.get("name", filename),
                "run": doc.get("run", "UNSTART"),
                "chunk_count": doc.get("chunk_count", 0),
                "dataset_id": doc.get("dataset_id", dataset_id),
            }
        except Exception as exc:
            logger.warning("upload_document(%r, %r) failed: %s", dataset_id, filename, exc)
            return None

    def parse_document(
        self,
        dataset_id: str,
        document_id: str,
        *,
        timeout_s: float = 30.0,
        interval_s: float = 0.5,
    ) -> dict[str, Any] | None:
        """Trigger parsing of *document_id* and poll to a terminal status.

        The trigger re-runs a FAILED document from scratch (RAGFlow clears the
        old chunks), so this verb doubles as the re-parse path.  The poll is
        bounded with the same discipline as ``upsert_memory`` (default ~30s cap
        at ~0.5s interval).  Returns the observed status — ``DONE`` / ``FAIL`` /
        ``CANCEL`` on terminal, ``RUNNING`` when the bound expired — so a
        timeout never masquerades as success.  ``None`` on degradation.
        """
        try:
            resp = self._client.post(
                f"/datasets/{dataset_id}/documents/parse",
                json={"document_ids": [document_id]},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(data.get("message", "parse trigger failed"))
            if (data.get("data") or {}).get("success_count", 0) < 1:
                return None
            return self._poll_document(
                dataset_id, document_id, timeout_s=timeout_s, interval_s=interval_s
            )
        except Exception as exc:
            logger.warning("parse_document(%r, %r) failed: %s", dataset_id, document_id, exc)
            return None

    def _poll_document(
        self,
        dataset_id: str,
        document_id: str,
        *,
        timeout_s: float,
        interval_s: float,
    ) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout_s
        while True:
            doc = self._get_document_status(dataset_id, document_id)
            if doc is None:
                return None
            if doc.get("run") in self._TERMINAL_RUNS:
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(interval_s)
        return {
            "document_id": document_id,
            "run": doc.get("run", "UNSTART"),
            "chunk_count": doc.get("chunk_count", 0),
            "progress_msg": doc.get("progress_msg") or None,
        }

    def _get_document_status(self, dataset_id: str, document_id: str) -> dict[str, Any] | None:
        """Fetch one document's parse status; ``None`` when unavailable."""
        resp = self._client.get(f"/datasets/{dataset_id}/documents", params={"id": document_id})
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("code") != 0:
            return None
        docs = data.get("data", {}).get("docs") or []
        if not docs:
            return None
        return docs[0]

    def document_exists(self, dataset_id: str, document_id: str) -> bool | None:
        """``True``/``False`` when RAGFlow answered; ``None`` when it could not be asked."""
        try:
            resp = self._client.get(f"/datasets/{dataset_id}/documents", params={"id": document_id})
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") == 0:
                return bool((data.get("data") or {}).get("docs"))
            msg = data.get("message", "")
            if "don't own" in msg or "not own" in msg:
                return False
            raise RuntimeError(msg or "document lookup failed")
        except Exception as exc:
            logger.warning("document_exists(%r, %r) failed: %s", dataset_id, document_id, exc)
            return None

    def list_documents(
        self, dataset_id: str, *, page: int = 1, page_size: int = 30
    ) -> dict[str, Any] | None:
        """List documents (with parse status) in *dataset_id*, newest first.

        Returns ``{"total": int, "documents": [...]}`` or ``None`` on degradation.
        """
        try:
            resp = self._client.get(
                f"/datasets/{dataset_id}/documents",
                params={"page": page, "page_size": page_size},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(data.get("message", "list documents failed"))
            payload = data.get("data") or {}
            docs = payload.get("docs") or []
            return {
                "total": payload.get("total", len(docs)),
                "documents": [self._normalize_document(d) for d in docs],
            }
        except Exception as exc:
            logger.warning("list_documents(%r) failed: %s", dataset_id, exc)
            return None

    @staticmethod
    def _normalize_document(doc: dict[str, Any]) -> dict[str, Any]:
        return {
            "document_id": doc.get("id", ""),
            "name": doc.get("name", ""),
            "run": doc.get("run", "UNSTART"),
            "chunk_count": doc.get("chunk_count", 0),
            "progress_msg": doc.get("progress_msg") or None,
        }

    def list_corpus_documents(
        self, tenant: str, *, dataset_id: str | None = None, page_size: int = 100, bind: bool = True
    ) -> dict[str, Any] | None:
        """List ALL documents of the tenant's corpus dataset, including age.

        Read-only: returns ``None`` (never creates anything) when the tenant
        has no dataset or the call degrades. Each document carries
        ``create_time`` as epoch SECONDS — RAGFlow v0.27.2 serializes the
        raw value in epoch milliseconds, normalized here (values that are
        already seconds are left untouched) because the retention age basis
        is compared against Python timestamps, plus its ``meta_fields``.
        ``complete`` is ``False`` when fewer documents than RAGFlow's total
        were listed, so a caller never treats a partial page as the corpus.
        ``bind=False`` (a dry run) never writes a legacy binding. ``dataset_id`` (a
        server-resolved named dataset of ``tenant``) replaces the default dataset.
        """
        try:
            ds_id = dataset_id or self.find_dataset(tenant, bind=bind)
            if ds_id is None:
                return None
            documents: list[dict[str, Any]] = []
            page = 1
            total: int | None = None
            while True:
                resp = self._client.get(
                    f"/datasets/{ds_id}/documents",
                    params={"page": page, "page_size": page_size},
                )
                resp.raise_for_status()
                data = resp.json()
                if data.get("code") != 0:
                    raise RuntimeError(data.get("message", "list documents failed"))
                payload = data.get("data") or {}
                docs = payload.get("docs") or []
                if total is None:
                    total = int(payload.get("total", len(docs)) or 0)
                for d in docs:
                    raw_ct = d.get("create_time")
                    # RAGFlow hands back epoch MILLISECONDS; epoch seconds
                    # would need >1e11 only after the year 5138.
                    if isinstance(raw_ct, (int, float)) and raw_ct > 1e11:
                        raw_ct = raw_ct / 1000.0
                    documents.append(
                        {
                            "document_id": d.get("id", ""),
                            "name": d.get("name", ""),
                            "run": d.get("run", "UNSTART"),
                            "chunk_count": d.get("chunk_count", 0),
                            "create_time": raw_ct,
                            "meta_fields": d.get("meta_fields") or {},
                        }
                    )
                if not docs or len(documents) >= total:
                    break
                page += 1
                if page > 1000:
                    logger.warning("list_corpus_documents(%r): pagination guard tripped", tenant)
                    break
            return {
                "dataset_id": ds_id,
                "documents": documents,
                "complete": len(documents) >= (total or 0),
            }
        except Exception as exc:
            logger.warning("list_corpus_documents(%r) failed: %s", tenant, exc)
            return None

    def download_document(self, dataset_id: str, document_id: str) -> bytes | None:
        """Return one document's raw file bytes; ``None`` on a non-200 or an error.

        RAGFlow reports a download error as an HTTP 200 JSON envelope, so a JSON
        body is an error too (projections are ``text/plain``).
        """
        try:
            resp = self._client.get(f"/datasets/{dataset_id}/documents/{document_id}")
            if resp.status_code != 200 or "json" in resp.headers.get("content-type", ""):
                return None
            return resp.content
        except Exception as exc:
            logger.warning("download_document(%r, %r) failed: %s", dataset_id, document_id, exc)
            return None

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        """Delete one corpus document by id.

        Returns ``True`` on apparent success or already-gone, ``False`` on
        degradation — the same contract as :meth:`delete_memory`.
        """
        try:
            resp = self._client.request(
                "DELETE",
                f"/datasets/{dataset_id}/documents",
                json={"ids": [document_id]},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                msg = data.get("message", "")
                if "don't own" in msg or "not own" in msg:
                    return True  # already gone
                raise RuntimeError(msg or "delete document failed")
            return True
        except Exception as exc:
            logger.warning(
                "delete_corpus_document(%r, %r) failed: %s", dataset_id, document_id, exc
            )
            return False

    def delete_dataset(self, dataset_id: str) -> bool:
        """Delete a whole dataset by id; ``False`` (logged) on any failure.

        Already gone counts as success: RAGFlow reports a missing id as
        ``lacks permission``, so a retried purge converges.
        """
        try:
            resp = self._client.request("DELETE", "/datasets", json={"ids": [dataset_id]})
            resp.raise_for_status()
            data = resp.json()
            message = str(data.get("message", ""))
            if data.get("code") == 0 or "lacks permission" in message or "not found" in message:
                return True
            logger.warning("delete_dataset(%r) failed: %s", dataset_id, message)
        except Exception as exc:
            logger.warning("delete_dataset(%r) failed: %s", dataset_id, exc)
        return False
