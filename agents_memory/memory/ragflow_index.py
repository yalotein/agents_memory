"""Thin RAGFlow client for the agents_memory wedge.

Provides :class:`RagflowIndex` — a tenant-scoped wrapper over the RAGFlow REST
API through one ``httpx.Client``.  When ``RAGFLOW_API_KEY`` is unset
``from_env`` returns the no-op index so that callers never need to branch on
environment configuration.  Corpus document operations live in
:mod:`agents_memory.memory.ragflow_documents`, the memory-copy search, upsert and delete in
:mod:`agents_memory.memory.ragflow_memory_ops`.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import os
import threading
from typing import Any

import httpx

from .errors import MemoryError, MemoryErrorCode
from .ragflow_documents import DocumentOps
from .ragflow_memory_ops import MemoryOps
from .ragflow_noop import _NoOpRagflowIndex
from .ragflow_tenants import RagflowTenants
from .scope_datasets import named_scope_id

__all__ = ["RagflowIndex", "_NoOpRagflowIndex", "scoped"]

logger = logging.getLogger(__name__)


class RagflowIndex(DocumentOps, MemoryOps):
    """Tenant-scoped RAGFlow index client.

    ``search`` raises on transport or RAGFlow errors (the repo maps that to a
    degraded envelope).  Every other method catches exceptions, logs them, and
    returns degraded / empty results — it never raises to the caller.
    """

    is_noop = False
    tenants: RagflowTenants | None = None
    _mode = "service"  # "tenant" on a for_scope view holding a workspace token
    _user: str | None = (
        None  # the acting member: team-scope binding and tenant reads need one under RLS
    )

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

    def opaque_dataset_name(self, workspace_id: str, key: str) -> str:
        """RAGFlow name of a named dataset (never shown to people): ``<prefix>::<ws>::ds::<key>``."""
        return self._dataset_name(named_scope_id(workspace_id, key))

    # -- dataset binding (agents_memory.scope_datasets, 0012) -----------------

    def attach_bindings(self, store: Any) -> None:
        """Attach the binding store (any object with ``MemoryRepo.bound_dataset_id``
        and ``MemoryRepo.bind_dataset``). Without one, every resolution fails closed.
        The workspace tenants (P10-5) are attached from the environment with it."""
        self._bindings = store
        self.attach_tenants(RagflowTenants.from_env(store))

    def attach_tenants(self, tenants: RagflowTenants | None) -> None:
        self.tenants = tenants  # None keeps every document call on the service key

    def as_user(self, user: str | None) -> RagflowIndex:
        """A view whose binding and tenant reads run as ``user`` (see :func:`acting`)."""
        view = copy.copy(self)
        view._user = user
        return view

    def for_scope(self, scope_id: str, *, write: bool) -> RagflowIndex:
        """The index view for one workspace's documents, by its tenant status (read every call).

        ``active`` -> the workspace token; no row (or ``pending``/``failed``) and no documents
        binding -> provision the tenant once. Anything else, including a legacy or rolled-back
        binding and a deployment without tenancy, raises ``WORKSPACE_PREPARING``: the service key
        never serves documents (ARCH-02). ``write`` is kept for callers; reads and writes route alike.
        Memory datasets never go through here.
        """
        tenants = self.tenants
        if tenants is None:
            raise _preparing()
        row = tenants.status_of(scope_id, user=self._user)
        status = row.status if row else None
        if status == "active":
            return self._tenant_view(scope_id)
        legacy = (
            self._bindings is not None
            and self._bindings.bound_dataset_id(scope_id, user=self._user) is not None
        )
        if (
            status in (None, "pending", "failed")
            and not legacy
            and tenants.request_tenant(scope_id, user=self._user).status == "active"
        ):
            return self._tenant_view(scope_id)
        raise _preparing()

    def _tenant_view(self, scope_id: str) -> RagflowIndex:
        token = self.tenants.token_for(scope_id, user=self._user)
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
                base_url=f"{self._base_url}/api/v1",
                headers={"Authorization": f"Bearer {token}"},
                timeout=30.0,
            )
        return self._token_clients[key]

    def ensure_dataset(self, tenant: str) -> str | None:
        """Return the scope's bound documents dataset, creating it on a miss.

        Returns the dataset id, or ``None`` on degradation.
        """
        return self._resolve_dataset(tenant, create=True)

    def find_dataset(self, tenant: str, *, bind: bool = True) -> str | None:
        """Return the scope's bound documents dataset without ever creating one."""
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

        Any error logs and returns ``None``; nothing is created unless the lookup itself
        succeeded. ``strict=True`` raises instead, so a caller can tell "no dataset" from
        "unknown". With tenancy attached the service key resolves no documents dataset:
        those live in the workspace tenant. ``bind`` is kept for callers (no backfill writes).
        """
        if not scope_id:
            return None
        if self.tenants is not None and self._mode == "service" and purpose == "documents":
            return None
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
                ds_id = store.bound_dataset_id(scope_id, purpose, user=self._user)
                if ds_id is None and create:
                    fresh = self._create_dataset(self._dataset_name(scope_id, purpose))
                    store.bind_dataset(scope_id, fresh, purpose, user=self._user)
                    ds_id = store.bound_dataset_id(scope_id, purpose, user=self._user)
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
        """Exact-name lookup (the migration finds a half-created target with it); ``None`` when absent,
        raises when ambiguous or failed.
        """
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


def _preparing() -> MemoryError:
    return MemoryError(code=MemoryErrorCode.WORKSPACE_PREPARING)


def acting(index: Any, user: str | None) -> Any:
    """``index`` acting for ``user``: a team scope's binding and tenant rows are readable under
    RLS only in a member's checked context. Indexes without ``as_user`` (fakes, no-op) as is."""
    as_user = getattr(index, "as_user", None)
    return as_user(user) if callable(as_user) and user else index


def scoped(index: Any, scope_id: str, *, write: bool, user: str | None = None) -> Any:
    """``index.for_scope(...)`` when the index routes by tenant; any other index as is."""
    index = acting(index, user)
    for_scope = getattr(index, "for_scope", None)
    return for_scope(scope_id, write=write) if callable(for_scope) else index
