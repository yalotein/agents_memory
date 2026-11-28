"""Named document datasets of one workspace tenant, and retrieval across several datasets (P11-2).

``DatasetOps`` is a mixin of :class:`RagflowIndex`; call it on a ``for_scope`` view, whose
``_client`` carries the workspace token. Names are opaque (``<prefix>::<ws>::ds::<key>``);
the human name lives in Postgres only.
"""

from __future__ import annotations

import logging
from typing import Any

from .error_catalog import warning

logger = logging.getLogger("agents_memory.memory.ragflow_index")

EMBEDDING_MISMATCH_PREFIXES = (
    "Cannot search across datasets where some have embedding models",
    "Datasets use different embedding models",
)


class DatasetOps:
    """Create and delete named datasets; the mixed-embedding retrieval fallback."""

    def create_documents_dataset(self, workspace_id: str, key: str) -> str:
        """Create the named dataset with the tenant's default embedding; return its id.

        A lost or failed create deletes every dataset carrying the exact opaque name, then
        raises ``RuntimeError("dataset_create_failed")``.
        """
        name = self.opaque_dataset_name(workspace_id, key)
        try:
            return self._create_dataset(name)
        except Exception as exc:
            logger.warning(
                "create_documents_dataset(%r) failed: %s", workspace_id, type(exc).__name__
            )
        try:
            resp = self._client.get("/datasets", params={"name": name})
            resp.raise_for_status()
            data = resp.json()
            for row in (data.get("data") or []) if data.get("code") == 0 else []:
                self.delete_dataset(str(row["id"]))
        except Exception as exc:
            logger.warning("orphan cleanup for %r failed: %s", workspace_id, type(exc).__name__)
        raise RuntimeError("dataset_create_failed")

    def delete_named_dataset(
        self, workspace_id: str, dataset_id: str, *, created_key: str | None = None
    ) -> bool:
        """Delete one named dataset of ``workspace_id``; never the default, never ``delete_all``.

        ``ValueError`` (before the DELETE) when the id is not a non-empty ``str`` or is neither a
        bound named dataset of the workspace nor, with ``created_key``, the just-created one.
        """
        if not isinstance(dataset_id, str) or not dataset_id:
            raise ValueError("dataset_id must be a non-empty string")
        row = (
            self._bindings.workspace_dataset(workspace_id, dataset_id, user=self._user)
            if self._bindings is not None
            else None
        )
        if not (row and not row["is_default"]) and not (
            created_key is not None
            and self._dataset_name_of(dataset_id)
            == self.opaque_dataset_name(workspace_id, created_key)
        ):
            raise ValueError("dataset_id is not a named dataset of this workspace")
        try:
            resp = self._client.request("DELETE", "/datasets", json={"ids": [dataset_id]})
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.warning("delete_named_dataset(%r) failed: %s", workspace_id, type(exc).__name__)
            return False
        if data.get("code") == 0:
            errors = (
                (data.get("data") or {}).get("errors")
                if isinstance(data.get("data"), dict)
                else None
            )
            if errors:
                logger.warning(
                    "delete_named_dataset(%r): %d %s errors",
                    workspace_id,
                    len(errors),
                    type(errors[0]).__name__,
                )
            return True
        # The token is the workspace's own and the id came from its row: gone already.
        if "lacks permission" in str(data.get("message", "")):
            return True
        logger.warning("delete_named_dataset(%r) failed: code %s", workspace_id, data.get("code"))
        return False

    def _dataset_name_of(self, dataset_id: str) -> str | None:
        try:
            resp = self._client.get("/datasets", params={"id": dataset_id})
            resp.raise_for_status()
            data = resp.json()
            rows = (data.get("data") or []) if data.get("code") == 0 else []
            return str(rows[0].get("name")) if len(rows) == 1 else None
        except Exception as exc:
            logger.warning("dataset name lookup failed: %s", type(exc).__name__)
            return None

    def _retrieve(
        self, body: dict[str, Any], dataset_ids: list[str]
    ) -> tuple[list[dict], list[dict]]:
        """One ``/retrieval`` over ``dataset_ids``; per dataset when their embeddings differ.

        Returns ``(chunks, warnings)``; raises ``_RetrievalError`` with the first payload on
        any other non-zero code.
        """
        payload = self._post_retrieval({**body, "dataset_ids": list(dataset_ids)})
        if payload.get("code") == 0:
            return (payload.get("data") or {}).get("chunks") or [], []
        message = str(payload.get("message", ""))
        if payload.get("code") != 102 or not message.startswith(EMBEDDING_MISMATCH_PREFIXES):
            raise _RetrievalError(payload)
        chunks: list[dict] = []
        for ds_id in dataset_ids:
            one = self._post_retrieval({**body, "dataset_ids": [ds_id]})
            if one.get("code") == 0:
                chunks += (one.get("data") or {}).get("chunks") or []
            elif "no chunk found" not in str(one.get("message", "")).lower():
                raise _RetrievalError(one)
        chunks.sort(key=lambda c: c.get("similarity") or 0.0, reverse=True)
        return chunks, [warning("MIXED_EMBEDDINGS", {"datasets": len(dataset_ids)})]

    def _post_retrieval(self, body: dict[str, Any]) -> dict[str, Any]:
        response = self._client.post("/retrieval", json=body)
        response.raise_for_status()
        return response.json()


class _RetrievalError(RuntimeError):
    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(payload.get("message", "RAGFlow retrieval failed"))
        self.payload = payload
