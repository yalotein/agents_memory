"""Structured errors for the memory store — closed envelope, transport-agnostic.

This reuses the *shape* of the langchain_agent error envelope
(``extensions/custom_services/langchain_agent/error_handlers.py``): an
``ErrorCode`` enum plus an ``ErrorDetail``-style payload
(``code``/``message``/``details``/``timestamp``/``request_id``). It does NOT
import that module, because that module is FastAPI-coupled (``JSONResponse``)
and its handler lazily imports siblings absent from this snapshot. The repo
layer must stay free of any web framework, so the codes/shape are mirrored here
and the MCP server (T4) maps these exceptions onto the HTTP/JSON envelope.

Design invariant: a DSN that is unreachable MUST surface a *structured* error
(``MemoryStoreUnavailable`` / ``MEMORY_STORE_UNAVAILABLE``) — never a silent
empty result. Every public ``repo`` method that touches Postgres raises one of
these on failure.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class MemoryErrorCode(str, Enum):
    """Closed set of memory-store error codes.

    Names/values are aligned with the langchain_agent ``ErrorCode`` enum where
    they overlap (``NOT_FOUND``, ``CONFLICT``, ``UNAUTHORIZED``,
    ``VALIDATION_ERROR``, ``INTERNAL_ERROR``) so the MCP layer can map them onto
    the existing envelope without translation. ``MEMORY_STORE_UNAVAILABLE`` is
    the net-new code for the DSN-unreachable invariant.
    """

    MEMORY_STORE_UNAVAILABLE = "MEMORY_STORE_UNAVAILABLE"  # DSN down / cannot reach Postgres
    NOT_FOUND = "NOT_FOUND"  # ownership-404: scope has no such investigation/claim
    CONFLICT = "CONFLICT"  # idempotency / unique violation
    VALIDATION_ERROR = "VALIDATION_ERROR"  # bad arguments to a repo method
    UNAUTHORIZED = "UNAUTHORIZED"  # reserved for the MCP auth seam (T1/T4)
    INTERNAL_ERROR = "INTERNAL_ERROR"  # unexpected store failure


@dataclass
class MemoryErrorDetail:
    """The serializable error envelope (mirror of langchain_agent.ErrorDetail)."""

    code: MemoryErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        # Enum -> str for JSON friendliness (matches use_enum_values upstream).
        d["code"] = self.code.value
        return d


class MemoryError(Exception):
    """Base class for all structured memory-store errors.

    Carries a :class:`MemoryErrorDetail` so callers (MCP/CLI) can emit the closed
    envelope without re-deriving the code/message.
    """

    code: MemoryErrorCode = MemoryErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        code: MemoryErrorCode | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.detail = MemoryErrorDetail(
            code=self.code,
            message=message,
            details=details or {},
        )

    def to_envelope(self) -> dict[str, Any]:
        """Return ``{"error": {...}}`` — the same closed shape as upstream."""
        return {"error": self.detail.to_dict()}


class MemoryStoreUnavailable(MemoryError):
    """The Postgres store could not be reached (DSN down, connect/timeout/op error).

    CRITICAL invariant: this is raised instead of returning an empty/silent
    result so the caller never mistakes "store is down" for "no memory yet".
    """

    code = MemoryErrorCode.MEMORY_STORE_UNAVAILABLE


class InvestigationNotFound(MemoryError):
    """No investigation matches the (tenant, user_id, investigation_id) scope.

    This is an ownership-404: it is also what a cross-tenant read collapses to,
    so user B asking for user A's investigation gets *not found*, never A's data.
    """

    code = MemoryErrorCode.NOT_FOUND


class ValidationError(MemoryError):
    """A repo method was called with invalid arguments."""

    code = MemoryErrorCode.VALIDATION_ERROR
