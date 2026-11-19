"""Global exception handling for the FastAPI app.

Every unhandled exception becomes the closed envelope
``{"error": {code, message, details, timestamp, request_id}}``. HTTP and
Pydantic errors map to their codes; anything else is ``INTERNAL_ERROR`` with a
generic English message (the exception text only in debug mode). A middleware
stamps an ``X-Request-ID`` header on every response.
"""

import logging
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from fastapi import Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ErrorCode(str, Enum):
    """Error codes carried in the envelope."""

    # General
    INTERNAL_ERROR = "INTERNAL_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"

    # Authentication / authorization
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    INVALID_TOKEN = "INVALID_TOKEN"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"

    # Agent
    AGENT_ERROR = "AGENT_ERROR"
    AGENT_EXECUTION_ERROR = "AGENT_EXECUTION_ERROR"
    CACHE_ERROR = "CACHE_ERROR"


@dataclass
class ErrorDetail:
    """Error envelope body."""

    code: ErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    stack_trace: str | None = None


class ErrorResponse(BaseModel):
    """Standard error response model."""

    error: ErrorDetail

    class Config:
        use_enum_values = True


# HTTP status per error code
STATUS_CODE_MAP = {
    ErrorCode.INTERNAL_ERROR: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ErrorCode.VALIDATION_ERROR: status.HTTP_400_BAD_REQUEST,
    ErrorCode.NOT_FOUND: status.HTTP_404_NOT_FOUND,
    ErrorCode.CONFLICT: status.HTTP_409_CONFLICT,
    ErrorCode.RATE_LIMIT_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
    ErrorCode.UNAUTHORIZED: status.HTTP_401_UNAUTHORIZED,
    ErrorCode.FORBIDDEN: status.HTTP_403_FORBIDDEN,
    ErrorCode.INVALID_TOKEN: status.HTTP_401_UNAUTHORIZED,
    ErrorCode.TOKEN_EXPIRED: status.HTTP_401_UNAUTHORIZED,
    ErrorCode.AGENT_ERROR: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ErrorCode.AGENT_EXECUTION_ERROR: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ErrorCode.CACHE_ERROR: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


def create_error_response(
    code: ErrorCode,
    message: str,
    details: dict[str, Any] | None = None,
    include_stack: bool = False,
    request_id: str | None = None,
    status_override: int | None = None,
) -> JSONResponse:
    """Build the envelope response.

    ``include_stack`` adds the traceback (debug only); ``status_override``
    replaces the status from ``STATUS_CODE_MAP``.
    """
    error_detail = ErrorDetail(
        code=code,
        message=message,
        details=details or {},
        request_id=request_id or str(uuid.uuid4()),
    )

    if include_stack:
        error_detail.stack_trace = traceback.format_exc()

    http_status = status_override or STATUS_CODE_MAP.get(
        code, status.HTTP_500_INTERNAL_SERVER_ERROR
    )

    return JSONResponse(status_code=http_status, content={"error": error_detail.__dict__})


class ExceptionHandler:
    """Turn any exception into the standard envelope."""

    def __init__(self, debug: bool = False, log_errors: bool = True):
        """``debug`` exposes exception text and stack; ``log_errors`` logs each error."""
        self.debug = debug
        self.log_errors = log_errors

    async def handle_exception(self, request: Request, exc: Exception) -> JSONResponse:
        """Log the error and return its envelope."""
        request_id = (
            request.state.request_id if hasattr(request.state, "request_id") else str(uuid.uuid4())
        )

        if self.log_errors:
            logger.error(
                f"Request error: request_id={request_id}, "
                f"path={request.url.path}, "
                f"method={request.method}, "
                f"error={type(exc).__name__}: {exc!s}",
                exc_info=exc if self.debug else None,
            )

        return await self._handle_known_exceptions(request, exc, request_id)

    async def _handle_known_exceptions(
        self, request: Request, exc: Exception, request_id: str
    ) -> JSONResponse:
        """Map known exception types to codes."""

        # FastAPI HTTPException
        from fastapi import HTTPException

        if isinstance(exc, HTTPException):
            code = ErrorCode.VALIDATION_ERROR
            if exc.status_code == 401:
                code = ErrorCode.UNAUTHORIZED
            elif exc.status_code == 403:
                code = ErrorCode.FORBIDDEN
            elif exc.status_code == 404:
                code = ErrorCode.NOT_FOUND
            elif exc.status_code == 429:
                code = ErrorCode.RATE_LIMIT_EXCEEDED

            return create_error_response(
                code=code,
                message=exc.detail or str(exc),
                request_id=request_id,
                include_stack=self.debug,
                status_override=exc.status_code,
            )

        # Pydantic validation error
        from pydantic import ValidationError

        if isinstance(exc, ValidationError):
            return create_error_response(
                code=ErrorCode.VALIDATION_ERROR,
                message="Request validation failed",
                details={"errors": exc.errors()},
                request_id=request_id,
                include_stack=self.debug,
            )

        # Anything else
        return create_error_response(
            code=ErrorCode.INTERNAL_ERROR,
            message=str(exc) if self.debug else "Internal server error",
            request_id=request_id,
            include_stack=self.debug,
        )


def add_error_handlers(app, debug: bool = False) -> None:
    """Register the catch-all handler and the request-id middleware on ``app``.

    ``app.create_app`` -> ``_wire_hardening`` calls this for every app it
    builds (regression-covered by ``tests/test_error_envelope.py``).

    Example:
        ```python
        from fastapi import FastAPI
        from extensions.custom_services.langchain_agent.error_handlers import (
            add_error_handlers,
        )

        app = FastAPI()
        add_error_handlers(app, debug=True)
        ```
    """
    exception_handler = ExceptionHandler(debug=debug)

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        """Global exception handler."""
        return await exception_handler.handle_exception(request, exc)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        """Stamp a request id on the request and response."""
        import uuid

        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
