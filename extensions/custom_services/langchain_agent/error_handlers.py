"""
全局异常处理中间件

为 FastAPI 应用提供统一的异常处理和错误响应。

特性:
- 统一的错误响应格式
- 异常日志记录
- 错误分类和状态码映射
- 支持开发/生产环境的不同响应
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

# 日志配置
logger = logging.getLogger(__name__)


class ErrorCode(str, Enum):
    """错误代码枚举"""

    # 通用错误 (1xxx)
    INTERNAL_ERROR = "INTERNAL_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"

    # 认证/授权错误 (2xxx)
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    INVALID_TOKEN = "INVALID_TOKEN"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"

    # Supabase 相关错误 (3xxx)
    SUPABASE_ERROR = "SUPABASE_ERROR"
    SUPABASE_AUTH_ERROR = "SUPABASE_AUTH_ERROR"
    SUPABASE_RLS_ERROR = "SUPABASE_RLS_ERROR"
    SUPABASE_REQUEST_ERROR = "SUPABASE_REQUEST_ERROR"

    # RAGFlow/MCP 相关错误 (4xxx)
    RAGFLOW_ERROR = "RAGFLOW_ERROR"
    RAGFLOW_TRANSPORT_ERROR = "RAGFLOW_TRANSPORT_ERROR"
    RAGFLOW_TOOL_ERROR = "RAGFLOW_TOOL_ERROR"
    RAGFLOW_TIMEOUT = "RAGFLOW_TIMEOUT"

    # Agent 相关错误 (5xxx)
    AGENT_ERROR = "AGENT_ERROR"
    AGENT_EXECUTION_ERROR = "AGENT_EXECUTION_ERROR"
    CACHE_ERROR = "CACHE_ERROR"


@dataclass
class ErrorDetail:
    """错误详情"""

    code: ErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    stack_trace: str | None = None


class ErrorResponse(BaseModel):
    """标准错误响应模型"""

    error: ErrorDetail

    class Config:
        use_enum_values = True


# 状态码映射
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
    ErrorCode.SUPABASE_AUTH_ERROR: status.HTTP_401_UNAUTHORIZED,
    ErrorCode.SUPABASE_RLS_ERROR: status.HTTP_403_FORBIDDEN,
    ErrorCode.SUPABASE_REQUEST_ERROR: status.HTTP_502_BAD_GATEWAY,
    ErrorCode.SUPABASE_ERROR: status.HTTP_502_BAD_GATEWAY,
    ErrorCode.RAGFLOW_TRANSPORT_ERROR: status.HTTP_504_GATEWAY_TIMEOUT,
    ErrorCode.RAGFLOW_TOOL_ERROR: status.HTTP_502_BAD_GATEWAY,
    ErrorCode.RAGFLOW_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    ErrorCode.RAGFLOW_ERROR: status.HTTP_502_BAD_GATEWAY,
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
    """
    创建标准错误响应

    Args:
        code: 错误代码
        message: 错误消息
        details: 额外详情
        include_stack: 是否包含堆栈信息（仅开发环境）
        request_id: 请求 ID
        status_override: 覆盖 HTTP 状态码

    Returns:
        JSONResponse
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
    """
    全局异常处理器

    捕获应用中的所有异常并转换为标准错误响应。
    """

    def __init__(self, debug: bool = False, log_errors: bool = True):
        """
        初始化异常处理器

        Args:
            debug: 是否启用调试模式（包含堆栈信息）
            log_errors: 是否记录错误日志
        """
        self.debug = debug
        self.log_errors = log_errors

    async def handle_exception(self, request: Request, exc: Exception) -> JSONResponse:
        """
        处理异常

        Args:
            request: FastAPI 请求
            exc: 异常对象

        Returns:
            JSONResponse
        """
        # 生成请求 ID
        request_id = (
            request.state.request_id if hasattr(request.state, "request_id") else str(uuid.uuid4())
        )

        # 记录错误日志
        if self.log_errors:
            logger.error(
                f"Request error: request_id={request_id}, "
                f"path={request.url.path}, "
                f"method={request.method}, "
                f"error={type(exc).__name__}: {exc!s}",
                exc_info=exc if self.debug else None,
            )

        # 根据异常类型返回响应
        return await self._handle_known_exceptions(request, exc, request_id)

    async def _handle_known_exceptions(
        self, request: Request, exc: Exception, request_id: str
    ) -> JSONResponse:
        """处理已知异常类型"""

        # Supabase 异常
        # 可选的编排器集成：``supabase_memory`` 在部分快照中不存在，
        # 导入失败时记录原因并跳过专用映射，让异常落入通用信封。
        try:
            from .supabase_memory import (
                SupabaseAuthError,
                SupabaseRequestError,
                SupabaseRlsError,
            )
        except ImportError as import_exc:
            logger.warning(
                "supabase_memory sibling not importable (%s); "
                "skipping Supabase-specific error mapping",
                import_exc,
            )
        else:
            if isinstance(exc, SupabaseAuthError):
                return create_error_response(
                    code=ErrorCode.SUPABASE_AUTH_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

            if isinstance(exc, SupabaseRlsError):
                return create_error_response(
                    code=ErrorCode.SUPABASE_RLS_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

            if isinstance(exc, SupabaseRequestError):
                return create_error_response(
                    code=ErrorCode.SUPABASE_REQUEST_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

        # RAGFlow MCP 异常
        # 同样是可选集成：``ragflow_mcp`` 缺失时记录原因并跳过专用映射。
        try:
            from .ragflow_mcp import (
                RagflowMcpError,
                RagflowMcpToolError,
                RagflowMcpTransportError,
            )
        except ImportError as import_exc:
            logger.warning(
                "ragflow_mcp sibling not importable (%s); "
                "skipping RAGFlow-MCP-specific error mapping",
                import_exc,
            )
        else:
            if isinstance(exc, RagflowMcpTransportError):
                return create_error_response(
                    code=ErrorCode.RAGFLOW_TRANSPORT_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

            if isinstance(exc, RagflowMcpToolError):
                return create_error_response(
                    code=ErrorCode.RAGFLOW_TOOL_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

            if isinstance(exc, RagflowMcpError):
                return create_error_response(
                    code=ErrorCode.RAGFLOW_ERROR,
                    message=str(exc),
                    request_id=request_id,
                    include_stack=self.debug,
                )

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

        # Pydantic 验证错误
        from pydantic import ValidationError

        if isinstance(exc, ValidationError):
            return create_error_response(
                code=ErrorCode.VALIDATION_ERROR,
                message="请求参数验证失败",
                details={"errors": exc.errors()},
                request_id=request_id,
                include_stack=self.debug,
            )

        # 通用异常
        return create_error_response(
            code=ErrorCode.INTERNAL_ERROR,
            message=str(exc) if self.debug else "内部服务器错误",
            request_id=request_id,
            include_stack=self.debug,
        )


def add_error_handlers(app, debug: bool = False) -> None:
    """
    为 FastAPI 应用添加错误处理器

    NOTE (status): WIRED integration point. ``app.create_app`` →
    ``_wire_hardening`` calls this for every app it builds (see
    ``app.py``), registering the catch-all ``Exception`` handler and the
    request-id middleware. The catch-all lazily imports the optional
    orchestrator siblings ``supabase_memory`` / ``ragflow_mcp`` via
    canonical relative package paths; both are ABSENT in this snapshot,
    so those imports are guarded — a missing sibling is logged and the
    exception falls through to the closed generic ``INTERNAL_ERROR``
    envelope instead of crashing the handler with ``ModuleNotFoundError``
    (regression-covered by ``tests/test_error_envelope.py``). Kept
    deliberately; do not delete (it is a public contract, not dead code).

    Args:
        app: FastAPI 应用实例
        debug: 是否启用调试模式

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
        """全局异常处理器"""
        return await exception_handler.handle_exception(request, exc)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        """添加请求 ID 中间件"""
        import uuid

        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


# 测试
# NOTE (status): manual self-test harness, runnable via
# `python -m extensions.custom_services.langchain_agent.error_handlers`.
# Not part of the public contract and not imported anywhere; kept as a smoke
# test. The optional `supabase_memory` sibling is absent in this snapshot,
# so step 2 is skipped with a notice instead of crashing.
async def main():
    """测试异常处理器"""
    print("=" * 70)
    print("🧪 异常处理器测试")
    print("=" * 70)

    # 测试错误响应创建
    print("\n1. 创建错误响应")
    response = create_error_response(
        code=ErrorCode.VALIDATION_ERROR,
        message="测试错误",
        details={"field": "username"},
        include_stack=False,
    )
    print(f"  状态码: {response.status_code}")
    print(f"  内容: {response.body.decode()}")

    # 测试异常处理器（可选集成：supabase_memory 缺失时跳过）
    print("\n2. 测试异常处理")
    try:
        from .supabase_memory import SupabaseAuthError
    except ImportError as exc:
        print(f"  跳过: supabase_memory 不可用 ({exc})")
    else:
        handler = ExceptionHandler(debug=True)
        mock_request = type(
            "MockRequest",
            (),
            {
                "url": type("MockURL", (), {"path": "/test", "method": "POST"})(),
                "method": "POST",
                "state": type("MockState", (), {})(),
            },
        )()

        exc = SupabaseAuthError("测试认证错误")
        response = await handler.handle_exception(mock_request, exc)
        print(f"  状态码: {response.status_code}")

    print("\n" + "=" * 70)
    print("✅ 异常处理器测试完成")
    print("=" * 70)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
