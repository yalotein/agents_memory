"""Structured errors for the memory store — closed envelope, transport-agnostic.

Codes, HTTP statuses, CLI exits and the EN/ZH text all come from the one
catalog, :mod:`agents_memory.memory.error_catalog`. The repo layer stays free of
any web framework; HTTP, MCP and the CLI render :meth:`MemoryError.to_envelope`.

Design invariant: a DSN that is unreachable MUST surface a *structured* error
(``MemoryStoreUnavailable`` / ``STORE_UNAVAILABLE``) — never a silent
empty result. Every public ``repo`` method that touches Postgres raises one of
these on failure.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from .error_catalog import CATALOG, Lang, error_body

# The closed code set is exactly the catalog's (P4-2); text, statuses and exits live there.
MemoryErrorCode = Enum("MemoryErrorCode", {code: code for code in CATALOG}, type=str)
MemoryErrorCode.__doc__ = "Closed set of error codes: exactly ``error_catalog.CATALOG``."
# The platform request being served ("-" outside one); set by the platform's request-id middleware.
REQUEST_ID: ContextVar[str] = ContextVar("am_request_id", default="-")


@dataclass
class MemoryErrorDetail:
    """The serializable error envelope (mirror of langchain_agent.ErrorDetail)."""

    code: MemoryErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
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
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: MemoryErrorCode | None = None,
    ) -> None:
        if code is not None:
            self.code = code
        # The message is for logs and str(); the wire text always comes from the catalog.
        message = message or CATALOG[self.code.value]["en"]
        super().__init__(message)
        self.message = message
        self.detail = MemoryErrorDetail(
            code=self.code,
            message=message,
            details=details or {},
        )

    def to_envelope(self, lang: Lang = "en", request_id: str | None = None) -> dict[str, Any]:
        """Return the catalog envelope ``{"error": {code, message, message_zh, request_id, details}}``."""
        return error_body(self.code.value, lang, self.detail.details, request_id)


class MemoryStoreUnavailable(MemoryError):
    """The Postgres store could not be reached (DSN down, connect/timeout/op error).

    CRITICAL invariant: this is raised instead of returning an empty/silent
    result so the caller never mistakes "store is down" for "no memory yet".
    """

    code = MemoryErrorCode.STORE_UNAVAILABLE


class InvestigationNotFound(MemoryError):
    """No investigation matches the (tenant, user_id, investigation_id) scope.

    This is an ownership-404: it is also what a cross-tenant read collapses to,
    so user B asking for user A's investigation gets *not found*, never A's data.
    """

    code = MemoryErrorCode.NOT_FOUND


class ValidationError(MemoryError):
    """A repo method was called with invalid arguments."""

    code = MemoryErrorCode.VALIDATION_ERROR


def invalid_field(field: str, reason: str, **extra: Any) -> MemoryError:
    """``VALIDATION_ERROR`` naming one field and why; the rejected value is never echoed."""
    return MemoryError(
        code=MemoryErrorCode.VALIDATION_ERROR,
        details={"fields": [{"field": field, "reason": reason, **extra}]},
    )
