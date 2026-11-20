"""Thin RAGFlow client for the agents_memory wedge.

Provides :class:`RagflowIndex` — a tenant-scoped wrapper over the RAGFlow REST
API through one ``httpx.Client``.  When ``RAGFLOW_API_KEY`` is unset
``from_env`` returns the no-op index so that callers never need to branch on
environment configuration.  Corpus document operations live in
:mod:`extensions.memory.ragflow_documents`.
"""

from __future__ import annotations

import copy
import hashlib
import io
import logging
import os
import threading
import time
from contextlib import nullcontext
from typing import Any

import httpx

from .errors import MemoryError, MemoryErrorCode
from .ragflow_documents import DocumentOps
from .ragflow_noop import _NoOpRagflowIndex
from .ragflow_tenants import RagflowTenants, scope_lock

__all__ = ["RagflowIndex", "_NoOpRagflowIndex", "scoped"]

logger = logging.getLogger(__name__)


class RagflowIndex(DocumentOps):
    """Tenant-scoped RAGFlow index client.

    ``search`` raises on transport or RAGFlow errors (the repo maps that to a
    degraded envelope).  Every other method catches exceptions, logs them, and
    returns degraded / empty results — it never raises to the caller.
    """

    is_noop = False
    tenants: RagflowTenants | None = None
    _mode = "service"  # "tenant" on a for_scope view holding a workspace token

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
        # (scope_id, purpose, mode) -> dataset_id; a cutover or rollback changes the mode.
        self._datasets: dict[tuple[str, str, str], str] = {}
        # Single-flight guard for dataset resolution: projection runs on a thread
        # pool (_INDEX_WORKERS), and two workers racing the lookup-or-create
        # both created — RAGFlow deduplicates the name to "<name>(1)" and
        # exact-name lookups then silently split reads/writes across datasets.
        self._datasets_lock = threading.Lock()
        self._bindings: Any = None
        # shortcut: one client per workspace token, never evicted; bound by the workspace count.
        self._token_clients: dict[str, httpx.Client] = {}

        self._client: httpx.Client = httpx.Client(
            base_url=f"{self._base_url}/api/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    # -- class construction ---------------------------------------------------

    @classmethod
    def from_env(cls, *, bindings: Any = None) -> RagflowIndex | _NoOpRagflowIndex:
        """Build from environment.

        * ``RAGFLOW_API_KEY``   — required for a real instance.
        * ``RAGFLOW_BASE_URL``  — default ``http://127.0.0.1:9380``.
        * ``RAGFLOW_DATASET_PREFIX`` — default ``agent-memory``.

        If the API key is absent a no-op instance is returned. ``bindings``
        (a ``MemoryRepo``) is attached when given; see :meth:`attach_bindings`.
        """
        api_key = os.getenv("RAGFLOW_API_KEY")
        if not api_key:
            return _NoOpRagflowIndex()

        base_url = os.getenv(
            "RAGFLOW_BASE_URL", os.getenv("RAGFLOW_API_URL", "http://localhost:9380")
        )
        dataset_prefix = os.getenv("RAGFLOW_DATASET_PREFIX", "agent-memory")
        index = cls(api_key=api_key, base_url=base_url, dataset_prefix=dataset_prefix)
        if bindings is not None:
            index.attach_bindings(bindings)
        return index

    # -- internal helpers -----------------------------------------------------

    def _dataset_name(self, scope_id: str, purpose: str = "documents") -> str:
        name = f"{self._dataset_prefix}::{scope_id}"
        return name if purpose == "documents" else f"{name}::{purpose}"

    # -- dataset binding (agents_memory.scope_datasets, 0012) -----------------

    def attach_bindings(self, store: Any) -> None:
        """Attach the binding store (any object with ``MemoryRepo.bound_dataset_id``
        and ``MemoryRepo.bind_dataset``). Without one, every resolution fails closed.
        The workspace tenants (P10-5) are attached from the environment with it."""
        self._bindings = store
        self.attach_tenants(RagflowTenants.from_env(store))

    def attach_tenants(self, tenants: RagflowTenants | None) -> None:
        self.tenants = tenants  # None keeps every document call on the service key

    def for_scope(self, scope_id: str, *, write: bool) -> RagflowIndex:
        """The index view for one workspace's documents, by its tenant status (read every call).

        ``active`` -> the workspace token; a legacy documents binding -> the service key
        (reads only while ``migrating``); no binding -> provision the tenant once. Anything
        else raises ``WORKSPACE_PREPARING``. Memory datasets never go through here.
        """
        tenants = self.tenants
        if tenants is None:
            return self
        row = tenants.status_of(scope_id)
        status = row.status if row else None
        if status == "active":
            return self._tenant_view(scope_id)
        if status in ("retiring", "retired"):
            raise _preparing()
        legacy = self._bindings is not None and self._bindings.bound_dataset_id(scope_id) is not None
        if legacy and (status != "migrating" or not write):
            return self
        if status != "migrating" and tenants.request_tenant(scope_id).status == "active":
            return self._tenant_view(scope_id)
        raise _preparing()

    def _tenant_view(self, scope_id: str) -> RagflowIndex:
        token = self.tenants.token_for(scope_id)
        if token is None:  # the status moved on since it was read
            raise _preparing()
        view = copy.copy(self)  # shares bindings, tenants, the dataset cache and its lock
        view._client = self._client_for_token(token)
        view._mode = "tenant"
        return view

    def _client_for_token(self, token: str) -> httpx.Client:
        key = hashlib.sha256(token.encode()).hexdigest()
        if key not in self._token_clients:
            self._token_clients[key] = httpx.Client(
                base_url=f"{self._base_url}/api/v1", headers={"Authorization": f"Bearer {token}"},
                timeout=30.0)
        return self._token_clients[key]

    def ensure_dataset(self, tenant: str) -> str | None:
        """Return the scope's bound documents dataset, creating it on a miss.

        Returns the dataset id, or ``None`` on degradation.
        """
        return self._resolve_dataset(tenant, create=True)

    def find_dataset(self, tenant: str, *, bind: bool = True) -> str | None:
        """Return the scope's bound documents dataset without ever creating one.

        ``bind=False`` is a dry run: a legacy-name hit is returned unwritten.
        """
        return self._resolve_dataset(tenant, create=False, bind=bind)

    def _resolve_dataset(
        self,
        scope_id: str,
        *,
        purpose: str = "documents",
        create: bool,
        bind: bool = True,
        strict: bool = False,
    ) -> str | None:
        """Resolve ``(scope_id, purpose)`` to a dataset id by the stored binding.

        The legacy ``<prefix>::<scope>`` name is read once to backfill a scope
        that predates 0012; a name already bound to another scope (squatted) is
        never reused. Any error logs and returns ``None``; nothing is created
        unless the lookup itself succeeded. ``strict=True`` raises instead, so
        a caller can tell "no dataset" from "unknown". The memory purpose never
        had a legacy name, so it skips the legacy lookup.
        """
        if not scope_id:
            return None
        tenanted = self.tenants is not None and self._mode == "service" and purpose == "documents"
        backfill = True
        if tenanted:  # the service key never creates a documents dataset any more
            row = self.tenants.status_of(scope_id)
            if row is not None and row.status == "active":
                return None  # the binding names the tenant's own dataset
            create, backfill = False, row is None
        key = (scope_id, purpose, self._mode)
        cached = self._datasets.get(key)
        if cached:
            return cached
        store = self._bindings
        if store is None:
            if strict:
                raise RuntimeError("no binding store attached")
            logger.warning("dataset resolution for %r refused: no binding store attached", scope_id)
            return None
        try:
            with self._datasets_lock:
                cached = self._datasets.get(key)
                if cached:  # another worker resolved it while we waited
                    return cached
                name = self._dataset_name(scope_id, purpose)
                ds_id = store.bound_dataset_id(scope_id, purpose)
                if ds_id is None and purpose == "documents" and backfill:
                    # Serialized with request_tenant, which reads the binding to pick its status.
                    with scope_lock(store, scope_id) if tenanted else nullcontext(True) as got:
                        legacy = self._lookup_legacy_dataset(name) if got else None
                        if legacy and not bind:
                            return legacy
                        if legacy:
                            store.bind_dataset(scope_id, legacy, purpose)
                            ds_id = store.bound_dataset_id(scope_id, purpose)
                            if ds_id is None:
                                logger.warning(
                                    "legacy dataset of %r is bound to another scope; not reused",
                                    scope_id,
                                )
                if ds_id is None and create:
                    fresh = self._create_dataset(name)
                    store.bind_dataset(scope_id, fresh, purpose)
                    ds_id = store.bound_dataset_id(scope_id, purpose)
                    if ds_id != fresh:  # another process bound first: drop ours
                        self.delete_dataset(fresh)
                if ds_id:
                    self._datasets[key] = ds_id
                return ds_id
        except Exception as exc:
            if strict:
                raise
            logger.warning("dataset resolution for %r failed: %s", scope_id, exc)
            return None

    def _lookup_legacy_dataset(self, name: str) -> str | None:
        """Exact-name lookup; ``None`` when absent, raises when ambiguous or failed."""
        resp = self._client.get("/datasets", params={"name": name})
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") == 0:
            rows = data.get("data") or []
            if len(rows) > 1:
                raise RuntimeError("ambiguous")
            return str(rows[0]["id"]) if rows else None
        message = str(data.get("message", ""))
        if "lacks permission for dataset" in message:  # RAGFlow's "no such name"
            return None
        raise RuntimeError(message or "dataset lookup failed")

    def _create_dataset(self, name: str) -> str:
        # No embedding_model: RAGFlow falls back to the tenant default, which
        # avoids the <model_name>@<provider> validation of bare identifiers.
        payload = {"name": name, "chunk_method": self._chunk_method, "permission": "me"}
        resp = self._client.post("/datasets", json=payload)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") == 0:
            return str(data["data"]["id"])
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


def _preparing() -> MemoryError:
    return MemoryError(code=MemoryErrorCode.WORKSPACE_PREPARING)


def scoped(index: Any, scope_id: str, *, write: bool) -> Any:
    """``index.for_scope(...)`` when the index routes by tenant; any other index as is."""
    for_scope = getattr(index, "for_scope", None)
    return for_scope(scope_id, write=write) if callable(for_scope) else index
