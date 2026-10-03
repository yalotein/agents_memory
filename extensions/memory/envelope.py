"""Shared closed error envelopes (CQ-01 single-source).

Historically :func:`auth_envelope` was duplicated verbatim in both the MCP
server (:mod:`extensions.memory.server`) and the CLI
(:mod:`extensions.memory.cli`). One mapping lives here now; both call sites
import it, and the shape — the closed ``UNAUTHORIZED`` envelope with the
stable ``reason`` in ``details`` — is pinned by ``test_envelope.py``.
"""

from __future__ import annotations

from typing import Any

from extensions.auth.apikey import AuthError

from .errors import MemoryErrorCode, MemoryErrorDetail


def auth_envelope(exc: AuthError) -> dict[str, Any]:
    """Map an :class:`AuthError` onto the closed ``UNAUTHORIZED`` envelope.

    The envelope deliberately does not echo the presented key; only the stable
    ``reason`` (``missing``/``bad_prefix``/``unknown``/``revoked``) travels in
    ``details`` so a client can branch without string-matching.
    """
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.UNAUTHORIZED,
        message=str(exc) or "authentication failed",
        details={"reason": exc.reason},
    )
    return {"error": detail.to_dict()}
