"""Thin RAGFlow client for the agents_memory wedge.

Provides :class:`RagflowIndex` — a tenant-scoped, never-raising wrapper over the
RAGFlow REST API (via its Python SDK or plain httpx fallback).  When
``RAGFLOW_API_KEY`` is unset the class degrades to a no-op singleton so that
callers never need to branch on environment configuration.
"""

from __future__ import annotations

import logging
import os
import threading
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
    logger.debug("ragflow_sdk not available; semantic index disabled", exc_info=True)

_httpx: Any | None = None

try:
    import httpx  # type: ignore[import-untyped]

    _httpx = httpx
except Exception:
    logger.debug("httpx not available; HTTP fallback disabled", exc_info=True)


# ---------------------------------------------------------------------------
# No-op implementation (returned when RAGFLOW_API_KEY is absent)
# ---------------------------------------------------------------------------


class _NoOpRagflowIndex:
    """Degraded index that logs at debug and returns safe empty values."""

    is_noop = True

    def ensure_dataset(self, tenant: str) -> None:
        logger.debug("NoOpRagflowIndex.ensure_dataset(%r) — skipped", tenant)

    def find_dataset(self, tenant: str) -> None:
        """Read-only dataset lookup; the no-op index has no bound datasets."""
        logger.debug("NoOpRagflowIndex.find_dataset(%r) — skipped", tenant)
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

    def search_corpus(self, tenant: str, question: str, top_k: int = 5) -> dict[str, Any]:
        if not tenant:
            raise ValueError("tenant is required")
        return {"degraded": True, "reason": "ragflow_index_not_configured", "results": []}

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

    def list_corpus_documents(self, tenant: str) -> dict[str, Any] | None:
        logger.debug("NoOpRagflowIndex.list_corpus_documents(%r) — skipped", tenant)
        return None

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        logger.debug(
            "NoOpRagflowIndex.delete_corpus_document(%r, %r) — skipped", dataset_id, document_id
        )
        return False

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
        # Single-flight guard for ensure_dataset: projection runs on a thread
        # pool (_INDEX_WORKERS), and two workers racing the lookup-or-create
        # both created — RAGFlow deduplicates the name to "<name>(1)" and
        # exact-name lookups then silently split reads/writes across datasets.
        self._datasets_lock = threading.Lock()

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

    def _using_sdk(self) -> bool:
        return (
            _SDK_AVAILABLE and self._client is not None and hasattr(self._client, "create_dataset")
        )

    def _using_httpx(self) -> bool:
        return _httpx is not None and self._client is not None and hasattr(self._client, "post")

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
            if self._using_sdk():
                ds = self._client.get_dataset(name=name)  # type: ignore[union-attr]
                ds_id = getattr(ds, "id", None) if ds is not None else None
            elif self._using_httpx():
                ds_id = self._find_dataset_httpx(name)
            else:
                return None
            if ds_id:
                self._datasets[tenant] = str(ds_id)
                return str(ds_id)
        except Exception as exc:
            logger.warning("find_dataset(%r) failed: %s", tenant, exc)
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

        Each hit is a dict with ``content``, ``score``, ``document_id``,
        ``dataset_id`` and ``metadata`` — the uploading document's
        ``meta_fields`` (RAGFlow ``include_metadata`` enrichment).  Wedge
        writes upload ``wedge_tenant``, ``event_id``, ``namespace`` and
        ``thread_id`` with every memory, so a hit traces back to its scope:
        ``namespace == "investigation"`` means ``metadata["thread_id"]`` IS
        the investigation id.  Hits for documents without metadata carry
        ``metadata: {}``.  (The legacy SDK branch cannot enrich — the
        vendored SDK drops unknown chunk keys and exposes no
        ``include_metadata`` knob — so it keeps the pre-metadata hit shape.)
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
                return self._search_httpx(ds_id, question, top_k, threshold, merged_meta)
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

    def search_corpus(self, tenant: str, question: str, top_k: int = 5) -> dict[str, Any]:
        """Retrieve tenant corpus passages without the memory-only metadata filter.

        Corpus files and memory projections share the tenant-bound dataset, but
        only memory documents carry ``wedge_tenant`` chunk metadata. This method
        is deliberately scoped by the server-resolved tenant dataset ID and
        never accepts a caller-provided dataset ID.
        """
        if not tenant:
            raise ValueError("tenant is required")
        ds_id = self._datasets.get(tenant) or self.ensure_dataset(tenant)
        if ds_id is None:
            return {"degraded": True, "reason": "ragflow_dataset_unavailable", "results": []}
        if _httpx is None:
            # The vendored SDK retrieval path does not expose the full chunk
            # metadata needed for dependable source citations.
            return {
                "degraded": True,
                "reason": "ragflow_corpus_http_client_unavailable",
                "results": [],
            }
        try:
            response = _httpx.post(
                f"{self._base_url}/api/v1/retrieval",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "dataset_ids": [ds_id],
                    "question": question,
                    "page_size": max(1, min(int(top_k), 20)),
                    "similarity_threshold": 0.0,
                    "include_metadata": True,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("code") != 0:
                # RAGFlow reports an otherwise healthy empty dataset as a
                # retrieval error (code 102: "No chunk found"). Treat that
                # as an empty corpus only after the authenticated documents
                # endpoint confirms the dataset itself has no documents.
                if (
                    payload.get("code") == 102
                    and "no chunk found" in str(payload.get("message", "")).lower()
                ):
                    documents = _httpx.get(
                        f"{self._base_url}/api/v1/datasets/{ds_id}/documents",
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        params={"page": 1, "page_size": 1},
                        timeout=30.0,
                    )
                    documents.raise_for_status()
                    document_payload = documents.json()
                    document_data = document_payload.get("data") or {}
                    if (
                        document_payload.get("code") == 0
                        and document_data.get("total") == 0
                        and not document_data.get("docs")
                    ):
                        return {"degraded": False, "results": []}
                raise RuntimeError(payload.get("message", "RAGFlow retrieval failed"))
            chunks = (payload.get("data") or {}).get("chunks") or []
            return {
                "degraded": False,
                "results": [
                    {
                        "source_ref": chunk.get("document_keyword") or chunk.get("docnm_kwd") or "",
                        "document_id": chunk.get("document_id") or chunk.get("doc_id") or "",
                        "dataset_id": chunk.get("dataset_id") or chunk.get("kb_id") or ds_id,
                        "content": (chunk.get("content") or "")[:4000],
                        "score": chunk.get("similarity", 0.0),
                    }
                    for chunk in chunks
                    if not (chunk.get("document_metadata") or {}).get("wedge_tenant")
                    and not (chunk.get("document_metadata") or {}).get("event_id")
                ][: max(1, min(int(top_k), 20))],
            }
        except Exception as exc:
            logger.warning("search_corpus(%r) failed: %s", tenant, type(exc).__name__)
            return {"degraded": True, "reason": "ragflow_corpus_retrieval_failed", "results": []}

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
                logger.debug("update_meta_fields failed for %s", d.id, exc_info=True)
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

    # -- corpus file ingest (thin /api/v1 wrappers) ----------------------------
    #
    # These power the MCP corpus tools (option (b) of
    # docs/issues/2026-09-27-mcp-tools-lost-in-v0.27.2-sync.md): an
    # agent-facing upload -> parse -> chunks path over the plain REST surface,
    # without resurrecting the deleted SDK-tool server.  They intentionally
    # speak only the httpx path — the venv ships no ragflow_sdk.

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
            if not self._using_httpx():
                logger.warning("upload_document: httpx client unavailable — degrading")
                return None
            assert self._client is not None
            import io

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
            if not self._using_httpx():
                logger.warning("parse_document: httpx client unavailable — degrading")
                return None
            assert self._client is not None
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
        import time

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
        assert self._client is not None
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

    def list_documents(
        self, dataset_id: str, *, page: int = 1, page_size: int = 30
    ) -> dict[str, Any] | None:
        """List documents (with parse status) in *dataset_id*, newest first.

        Returns ``{"total": int, "documents": [...]}`` or ``None`` on degradation.
        """
        try:
            if not self._using_httpx():
                logger.warning("list_documents: httpx client unavailable — degrading")
                return None
            assert self._client is not None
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

    def _find_dataset_httpx(self, name: str) -> str | None:
        """List-by-name lookup ONLY — never creates the dataset.

        The retention enumeration uses this so enforcing a policy can never
        mint an empty ``agent-memory::<tenant>`` dataset as a side effect.
        """
        assert self._client is not None
        resp = self._client.get("/datasets", params={"name": name})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") == 0 and data.get("data"):
            return data["data"][0]["id"]
        return None

    def list_corpus_documents(self, tenant: str, *, page_size: int = 100) -> dict[str, Any] | None:
        """List ALL documents of the tenant's corpus dataset, including age.

        Read-only: returns ``None`` (never creates anything) when the tenant
        has no dataset or the call degrades. Each document carries
        ``create_time`` as epoch SECONDS — RAGFlow v0.27.2 serializes the
        raw value in epoch milliseconds, normalized here (values that are
        already seconds are left untouched) because the retention age basis
        is compared against Python timestamps.
        """
        try:
            if not self._using_httpx():
                logger.warning("list_corpus_documents: httpx client unavailable — degrading")
                return None
            assert self._client is not None
            ds_id = self._datasets.get(tenant)
            if ds_id is None:
                ds_id = self._find_dataset_httpx(self._dataset_name(tenant))
                if ds_id is None:
                    return None
                with self._datasets_lock:
                    self._datasets[tenant] = ds_id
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
                        }
                    )
                if not docs or len(documents) >= total:
                    break
                page += 1
                if page > 1000:
                    logger.warning("list_corpus_documents(%r): pagination guard tripped", tenant)
                    break
            return {"dataset_id": ds_id, "documents": documents}
        except Exception as exc:
            logger.warning("list_corpus_documents(%r) failed: %s", tenant, exc)
            return None

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        """Delete one corpus document by id.

        Returns ``True`` on apparent success or already-gone, ``False`` on
        degradation — the same contract as :meth:`delete_memory`.
        """
        try:
            if not self._using_httpx():
                logger.warning("delete_corpus_document: httpx client unavailable — degrading")
                return False
            assert self._client is not None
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

    # -- rebuild ---------------------------------------------------------------

    def rebuild_from_events(self, repo: Any, tenant: str) -> None:
        """Rebuild the vector index from the event-sourced store.

        .. deprecated::
            Deliberately unimplemented — decision recorded 2026-09-27 in
            ``docs/issues/2026-09-27-memory-wedge-gaps.md`` (wedge-gap-closure
            stream 1): a faithful rebuild is NOT thin over the existing repo
            seam.  ``upsert_memory`` is fed ``(tenant, event_id, text,
            meta_fields)`` by ``MemoryRepo._project_to_index``, but the repo
            exposes no read-path returning those fields tenant-wide —
            ``recall_memories`` is scoped per (tenant, user, namespace,
            thread), active-only, and LIMIT-bounded; there is no event-log
            replay reader and no tenant user enumeration.  A "rebuild" over
            that seam would silently miss rows (forgotten/redacted content,
            other users in the tenant, scopes beyond the scan limit) while
            looking like success — worse than no rebuild at all.

            The enabling seam is a repo concern (outside this module): either
            a tenant-scoped active-memory read exposing
            ``(event_id, content, kind, namespace, thread_id)``, or an
            event-log replay reader.  Until that lands, the explicit
            :class:`NotImplementedError` keeps the gap loud.

        :raises NotImplementedError: always, until the repo read-path exists.
        """
        raise NotImplementedError("rebuild_from_events is not yet implemented")
