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

    def test_from_env_with_key_returns_real_instance(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When RAGFLOW_API_KEY is present, from_env() yields a real instance."""
        monkeypatch.setenv("RAGFLOW_API_KEY", "sk-test-key")
        monkeypatch.setenv("RAGFLOW_API_URL", "http://localhost:9380")

        idx = ragflow_index.RagflowIndex.from_env()
        assert idx.is_noop is False

    def test_from_env_with_key_uses_default_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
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


# ---------------------------------------------------------------------------
# httpx upsert path — parse must be triggered explicitly
# ---------------------------------------------------------------------------


class _Resp:
    """Minimal httpx.Response stand-in."""

    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeClient:
    """Scripts responses per exact (method, path); records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self._scripts: dict[tuple[str, str], list[_Resp]] = {}

    def script(self, method: str, path: str, responses: list[_Resp]) -> _FakeClient:
        self._scripts[(method, path)] = list(responses)
        return self

    def _dispatch(self, method: str, path: str, **kwargs: object) -> _Resp:
        self.calls.append((method, path, kwargs))
        queue = self._scripts.get((method, path))
        if not queue:
            raise AssertionError(f"unscripted/exhausted call: {method} {path}")
        return queue.pop(0)

    def post(self, path: str, **kwargs: object) -> _Resp:
        return self._dispatch("POST", path, **kwargs)

    def get(self, path: str, **kwargs: object) -> _Resp:
        return self._dispatch("GET", path, **kwargs)

    def put(self, path: str, **kwargs: object) -> _Resp:
        return self._dispatch("PUT", path, **kwargs)

    def request(self, method: str, path: str, **kwargs: object) -> _Resp:
        return self._dispatch(method, path, **kwargs)


def _make_httpx_index(fake: _FakeClient) -> ragflow_index.RagflowIndex:
    idx = ragflow_index.RagflowIndex(api_key="sk-test", base_url="http://ragflow.test")
    assert idx.is_noop is False
    idx._client = fake
    return idx


class TestUpsertMemoryHttpx:
    """upsert_memory over the httpx seam triggers parse before polling."""

    def test_upsert_triggers_parse_then_polls_to_done(self) -> None:
        fake = (
            _FakeClient()
            # ensure_dataset: miss then create
            .script("GET", "/datasets", [_Resp({"code": 0, "data": []})])
            .script("POST", "/datasets", [_Resp({"code": 0, "data": {"id": "ds-1"}})])
            # pre-upsert delete probe (docs: []) then status poll (DONE) — same
            # endpoint, so both responses live in one script queue
            .script(
                "GET",
                "/datasets/ds-1/documents",
                [
                    _Resp({"code": 0, "data": {"docs": []}}),
                    _Resp({"code": 0, "data": {"docs": [{"id": "doc-1", "run": "DONE"}]}}),
                ],
            )
            # upload
            .script(
                "POST", "/datasets/ds-1/documents", [_Resp({"code": 0, "data": [{"id": "doc-1"}]})]
            )
            # meta_fields
            .script("PUT", "/datasets/ds-1/documents/doc-1", [_Resp({"code": 0, "data": True})])
            # parse trigger
            .script(
                "POST",
                "/datasets/ds-1/documents/parse",
                [_Resp({"code": 0, "data": {"success_count": 1}})],
            )
        )
        idx = _make_httpx_index(fake)

        assert idx.upsert_memory(tenant="t-1", event_id="evt-1", text="hello memory") is True

        parse_calls = [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/parse")]
        assert len(parse_calls) == 1, f"expected exactly one parse trigger, calls={fake.calls}"
        assert parse_calls[0][2]["json"] == {"document_ids": ["doc-1"]}


class TestCorpusSearchHttpx:
    def test_corpus_retrieval_uses_server_resolved_tenant_dataset_without_memory_filter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = []

        def post(url, **kwargs):
            calls.append((url, kwargs))
            return _Resp(
                {
                    "code": 0,
                    "data": {
                        "chunks": [
                            {
                                "document_keyword": "policy.pdf",
                                "document_id": "doc-1",
                                "dataset_id": "ds-team",
                                "content": "Policy evidence",
                                "similarity": 0.9,
                                "document_metadata": {},
                            },
                            {
                                "document_keyword": "memory.txt",
                                "document_id": "mem-1",
                                "dataset_id": "ds-team",
                                "content": "Other thread memory",
                                "similarity": 0.8,
                                "document_metadata": {
                                    "wedge_tenant": "team-1",
                                    "event_id": "evt-1",
                                },
                            },
                        ]
                    },
                }
            )

        monkeypatch.setattr(ragflow_index._httpx, "post", post)
        idx = ragflow_index.RagflowIndex(api_key="sk-test", base_url="http://ragflow.test")
        idx._datasets["team-1"] = "ds-team"

        result = idx.search_corpus("team-1", "policy question", top_k=3)

        assert result["degraded"] is False
        assert result["results"][0]["source_ref"] == "policy.pdf"
        assert result["results"][0]["document_id"] == "doc-1"
        assert len(result["results"]) == 1
        assert calls[0][0] == "http://ragflow.test/api/v1/retrieval"
        assert calls[0][1]["json"]["dataset_ids"] == ["ds-team"]
        assert calls[0][1]["json"]["include_metadata"] is True

    def test_corpus_retrieval_rejects_empty_tenant(self) -> None:
        idx = _make_httpx_index(_FakeClient())
        with pytest.raises(ValueError, match="tenant"):
            idx.search_corpus("", "question")

    def test_upsert_returns_false_when_parse_trigger_rejected(self) -> None:
        fake = (
            _FakeClient()
            # ensure_dataset: miss then create
            .script("GET", "/datasets", [_Resp({"code": 0, "data": []})])
            .script("POST", "/datasets", [_Resp({"code": 0, "data": {"id": "ds-1"}})])
            .script("GET", "/datasets/ds-1/documents", [_Resp({"code": 0, "data": {"docs": []}})])
            .script(
                "POST", "/datasets/ds-1/documents", [_Resp({"code": 0, "data": [{"id": "doc-1"}]})]
            )
            .script("PUT", "/datasets/ds-1/documents/doc-1", [_Resp({"code": 0, "data": True})])
            .script(
                "POST",
                "/datasets/ds-1/documents/parse",
                [_Resp({"code": 100, "message": "dataset not found"})],
            )
        )
        idx = _make_httpx_index(fake)

        assert idx.upsert_memory(tenant="t-1", event_id="evt-1", text="hello memory") is False


# ---------------------------------------------------------------------------
# ensure_dataset single-flight — concurrent first-touch must create once
# ---------------------------------------------------------------------------


class TestEnsureDatasetConcurrency:
    """Concurrent ``ensure_dataset`` for the same tenant creates one dataset.

    Regression test: two ``_INDEX_WORKERS`` projection threads raced the
    lookup-or-create and both created — RAGFlow deduplicated the name to
    "<name>(1)", writes split across the two datasets, and exact-name lookups
    (search / parse polling) missed half of them (surfaced live in the team
    shared-memory gate).
    """

    def test_concurrent_ensure_dataset_creates_once(self) -> None:
        import threading
        import time

        class _SlowResp(_Resp):
            # Widen the race window so all workers finish the lookup before
            # any create lands — without single-flight this forces duplicates.
            def json(self) -> dict:
                time.sleep(0.02)
                return super().json()

        fake = (
            _FakeClient()
            .script("GET", "/datasets", [_SlowResp({"code": 0, "data": []})])
            .script("POST", "/datasets", [_Resp({"code": 0, "data": {"id": "ds-1"}})])
        )
        idx = _make_httpx_index(fake)

        barrier = threading.Barrier(8)
        results: list[str | None] = []
        errors: list[BaseException] = []

        def _worker() -> None:
            try:
                barrier.wait(timeout=5)
                results.append(idx.ensure_dataset("t-1"))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert not errors, f"worker errors: {[type(e).__name__ for e in errors]}"
        assert results == ["ds-1"] * 8, f"results: {results}"
        creates = [c for c in fake.calls if c[0] == "POST" and c[1] == "/datasets"]
        assert len(creates) == 1, f"dataset created {len(creates)} times: {fake.calls}"
