"""Unit tests for the RagflowIndex no-op / default path.

These tests run hermetically — no live RAGFlow instance, no network, no DB.
They verify that:

1. ``RagflowIndex.from_env()`` with ``RAGFLOW_API_KEY`` unset returns a no-op
   instance (``is_noop`` is truthy) whose methods degrade gracefully.
2. ``from_env()`` with ``RAGFLOW_API_KEY`` set returns a real (non-no-op)
   instance.
3. ``search()`` refuses to run without a ``tenant`` argument.
4. All no-op methods return safe degraded results without raising.

The implementation under test lives in ``extensions.memory.ragflow_index``.
"""

from __future__ import annotations

import pytest

# The module under test does not exist yet — this is the TDD contract.
ragflow_index = pytest.importorskip(
    "extensions.memory.ragflow_index",
    reason="ragflow_index module not yet implemented",
)


class TestNoOpPath:
    """Hermetic tests for the no-op / default path."""

    def test_from_env_no_key_returns_noop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When RAGFLOW_API_KEY is absent, from_env() yields a no-op instance."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        monkeypatch.delenv("RAGFLOW_API_URL", raising=False)

        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True

    def test_noop_ensure_dataset_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No-op ensure_dataset degrades to None without raising."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True
        result = idx.ensure_dataset("tenant-a")
        assert result is None

    def test_noop_search_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No-op search degrades to an empty list without raising."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True
        result = idx.search(tenant="tenant-a", question="hello", top_k=3)
        assert result == []

    def test_noop_upsert_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No-op upsert degrades to False (matching the real bool contract)."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True
        result = idx.upsert_memory(
            tenant="tenant-a",
            event_id="evt-1",
            text="some memory",
            meta_fields={"key": "val"},
        )
        assert result is False

    def test_noop_delete_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No-op delete degrades to False (matching the real bool contract)."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True
        result = idx.delete_memory(tenant="tenant-a", event_id="evt-1")
        assert result is False


class TestEnvResolution:
    """Tests that from_env() correctly resolves the real vs. no-op path."""

    def test_from_env_with_key_returns_real_instance(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When RAGFLOW_API_KEY is present, from_env() yields a real instance."""
        monkeypatch.setenv("RAGFLOW_API_KEY", "sk-test-key")
        monkeypatch.setenv("RAGFLOW_API_URL", "http://localhost:9380")

        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is False

    def test_from_env_with_key_uses_default_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When only RAGFLOW_API_KEY is set, a default URL is used."""
        monkeypatch.setenv("RAGFLOW_API_KEY", "sk-test-key")
        monkeypatch.delenv("RAGFLOW_API_URL", raising=False)

        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is False
        # The internal base_url should fall back to the RAGFlow default.
        assert idx._base_url == "http://localhost:9380"


class TestTenantValidation:
    """Tests that search() enforces the tenant requirement."""

    def test_search_without_tenant_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """search() with a missing / empty tenant raises ValueError."""
        monkeypatch.setenv("RAGFLOW_API_KEY", "sk-test-key")
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is False

        with pytest.raises(ValueError, match="tenant"):
            idx.search(tenant="", question="hello")

        with pytest.raises(ValueError, match="tenant"):
            idx.search(tenant=None, question="hello")  # type: ignore[arg-type]

    def test_noop_search_still_requires_tenant(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Even the no-op search() validates tenant before degrading."""
        monkeypatch.delenv("RAGFLOW_API_KEY", raising=False)
        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is True

        with pytest.raises(ValueError, match="tenant"):
            idx.search(tenant="", question="hello")
