"""Shared closed error envelopes (CQ-01 single-source).

:func:`auth_envelope` maps an :class:`AuthError` for the MCP server
(:mod:`extensions.memory.server`) and the CLI (:mod:`extensions.memory.cli`);
the text comes from :mod:`extensions.memory.error_catalog`, pinned by
``test_envelope.py``.
"""

from __future__ import annotations

from typing import Any

from extensions.auth.apikey import AuthError

from .error_catalog import error_body


def auth_envelope(exc: AuthError) -> dict[str, Any]:
    """Map an :class:`AuthError` onto the closed ``UNAUTHORIZED`` envelope.

    The envelope deliberately does not echo the presented key; only the stable
    ``reason`` (``missing``/``bad_prefix``/``unknown``/``revoked``) travels in
    ``details`` so a client can branch without string-matching.
    """
    return error_body("UNAUTHORIZED", details={"reason": exc.reason})
