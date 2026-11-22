"""Recording fake of the ``httpx.Client`` that ``RagflowIndex`` holds.

Test support only (the leading ``_`` keeps pytest from collecting it). Assign
an instance to ``RagflowIndex._client``; RAGFlow is the only thing faked, our
own database never is.
"""

from __future__ import annotations

from collections.abc import Callable


class FakeResponse:
    """Minimal stand-in for ``httpx.Response``."""

    def __init__(
        self,
        payload: dict,
        status_code: int = 200,
        content: bytes = b"",
        headers: dict | None = None,
    ) -> None:
        self._payload = payload
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHttpClient:
    """Scripts responses per exact (method, path); records every call.

    ``script()`` queues responses for one endpoint; each matching call pops
    the next response. ``on_call()`` registers a hook that runs before the
    scripted response is returned. Unscripted calls and exhausted scripts fail
    the test loudly instead of silently returning wrong data. ``token`` is the
    bearer token the client stands for (a per-workspace tenant client).
    """

    def __init__(self, token: str | None = None) -> None:
        self.token = token
        self.calls: list[tuple[str, str, dict]] = []
        self._scripts: dict[tuple[str, str], list[FakeResponse]] = {}
        self._hooks: dict[tuple[str, str], Callable[[], object]] = {}

    def script(self, method: str, path: str, responses: list[FakeResponse]) -> FakeHttpClient:
        self._scripts[(method, path)] = list(responses)
        return self

    def on_call(self, method: str, path: str, fn: Callable[[], object]) -> FakeHttpClient:
        self._hooks[(method, path)] = fn
        return self

    def _dispatch(self, method: str, path: str, **kwargs: object) -> FakeResponse:
        self.calls.append((method, path, kwargs))
        hook = self._hooks.get((method, path))
        if hook is not None:
            hook()
        queue = self._scripts.get((method, path))
        if not queue:
            raise AssertionError(f"unscripted/exhausted call: {method} {path}")
        return queue.pop(0)

    def get(self, path: str, **kwargs: object) -> FakeResponse:
        return self._dispatch("GET", path, **kwargs)

    def post(self, path: str, **kwargs: object) -> FakeResponse:
        return self._dispatch("POST", path, **kwargs)

    def put(self, path: str, **kwargs: object) -> FakeResponse:
        return self._dispatch("PUT", path, **kwargs)

    def request(self, method: str, path: str, **kwargs: object) -> FakeResponse:
        return self._dispatch(method.upper(), path, **kwargs)
