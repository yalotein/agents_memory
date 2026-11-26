"""
分布式追踪模块

提供请求追踪、链路追踪等功能，用于调试和监控系统。

特性:
- Trace ID 和 Span ID 生成
- 请求上下文管理
- 链路追踪
- 性能监控

注意 (export 行为):
- 本模块**不**集成 OpenTelemetry，也不向任何外部后端导出 span。
- 完成的 trace（`finish_trace`）会通过本模块的标准 logger（``tracing``）
  以结构化记录（``extra={"trace": ...}``）的形式发出，便于日志聚合，
  但 span 数据本身仅驻留在内存中，进程退出即丢失。
- 活跃的 trace 上下文（``Tracer._context``）被限制为有界的 LRU 映射，
  以防止被中间件自动创建却未显式 finish 的 trace 无限累积。
"""

import contextlib
import contextvars
import logging
import re
import time
import uuid
from collections import OrderedDict
from typing import Any

from fastapi import Request, Response

from .tracing_models import Span, SpanKind, TraceContext

logger = logging.getLogger("tracing")

# 活跃 trace 上下文映射的最大条目数。超出后按 LRU 淘汰最旧的条目，
# 避免自动创建但未 finish 的 trace 导致 _context 无界增长。
DEFAULT_MAX_ACTIVE_TRACES = 1024


# ========== 追踪上下文 ==========

# 上下文变量（用于在异步调用间传递追踪信息）
trace_id_context: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
span_id_context: contextvars.ContextVar[str] = contextvars.ContextVar("span_id", default="")
parent_span_id_context: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "parent_span_id", default=None
)


# ========== 追踪器 ==========


class Tracer:
    """
    追踪器

    管理追踪上下文和 Span 的创建。
    """

    def __init__(
        self,
        service_name: str = "langchain-agent",
        max_active_traces: int = DEFAULT_MAX_ACTIVE_TRACES,
    ):
        self.service_name = service_name
        self.max_active_traces = max_active_traces
        # Bounded LRU map of active traces. Auto-created traces (from the
        # middleware / start_span) that are never explicitly finished
        # would otherwise grow this map without limit; the bound evicts the
        # oldest entries once max_active_traces is exceeded.
        self._context: OrderedDict[str, TraceContext] = OrderedDict()

    def start_trace(
        self,
        trace_id: str | None = None,
        span_name: str = "request",
        kind: SpanKind = SpanKind.SERVER,
        attributes: dict[str, Any] | None = None,
    ) -> TraceContext:
        """
        开始新的追踪

        Args:
            trace_id: 追踪 ID（自动生成如果为 None）
            span_name: Span 名称
            kind: Span 类型
            attributes: 属性

        Returns:
            TraceContext
        """
        if trace_id is None:
            trace_id = self._generate_trace_id()

        span_id = self._generate_span_id()

        root_span = Span(
            trace_id=trace_id,
            span_id=span_id,
            name=span_name,
            kind=kind,
            attributes=attributes or {},
        )

        context = TraceContext(trace_id=trace_id, root_span=root_span, current_span=root_span)

        self._context[trace_id] = context
        self._context.move_to_end(trace_id)
        self._evict_overflow()

        # 设置上下文变量
        trace_id_context.set(trace_id)
        span_id_context.set(span_id)
        parent_span_id_context.set(None)

        return context

    def _evict_overflow(self) -> None:
        """淘汰超出 max_active_traces 的最旧 trace 上下文 (LRU)。"""
        if self.max_active_traces <= 0:
            return
        while len(self._context) > self.max_active_traces:
            _, old_context = self._context.popitem(last=False)
            # 视作隐式完成：补齐 end_time 并发出结构化记录。
            self._emit_finished_trace(old_context, reason="evicted")

    def start_span(
        self,
        name: str,
        kind: SpanKind = SpanKind.INTERNAL,
        parent_span_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Span:
        """
        开始新的 Span

        Args:
            name: Span 名称
            kind: Span 类型
            parent_span_id: 父 Span ID
            attributes: 属性

        Returns:
            Span
        """
        trace_id = trace_id_context.get()

        if not trace_id:
            # 如果没有追踪上下文，创建一个
            context = self.start_trace()
            trace_id = context.trace_id

        span_id = self._generate_span_id()

        if parent_span_id is None:
            # 使用当前 Span 作为父
            parent_span_id = span_id_context.get()

        span = Span(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id or None,
            name=name,
            kind=kind,
            attributes=attributes or {},
        )

        # 更新上下文
        trace_id_context.set(trace_id)
        span_id_context.set(span_id)
        parent_span_id_context.set(parent_span_id)

        # 添加到追踪上下文
        if trace_id in self._context:
            self._context[trace_id].add_span(span)
            self._context.move_to_end(trace_id)

        return span

    def end_span(
        self, span: Span, status: str = "ok", attributes: dict[str, Any] | None = None
    ) -> None:
        """
        结束 Span

        Args:
            span: 要结束的 Span
            status: 状态
            attributes: 额外属性
        """
        span.end_time = time.time()
        span.status = status

        if attributes:
            span.attributes.update(attributes)

    def get_current_trace_id(self) -> str:
        """获取当前追踪 ID"""
        return trace_id_context.get()

    def get_current_span_id(self) -> str:
        """获取当前 Span ID"""
        return span_id_context.get()

    def get_trace_context(self, trace_id: str) -> TraceContext | None:
        """获取追踪上下文"""
        return self._context.get(trace_id)

    def finish_trace(self, trace_id: str) -> TraceContext | None:
        """完成追踪

        从活跃映射中移除该 trace，补齐 root span 的 end_time，并通过
        模块 logger 以结构化记录发出已完成的 trace（不导出到外部后端）。
        """
        context = self._context.pop(trace_id, None)
        if context and context.root_span and context.root_span.end_time is None:
            self.end_span(context.root_span)
        if context is not None:
            self._emit_finished_trace(context, reason="finished")
        return context

    def _emit_finished_trace(self, context: TraceContext, *, reason: str) -> None:
        """通过 logger 以结构化记录发出已完成的 trace（in-memory only，无 OTel 导出）。"""
        root = context.root_span
        if root is not None and root.end_time is None:
            self.end_span(root)
        with contextlib.suppress(Exception):  # pragma: no cover - logging must never break tracing
            logger.info(
                "trace %s %s (spans=%d)",
                context.trace_id,
                reason,
                len(context.spans),
                extra={
                    "trace": context.to_dict(),
                    "trace_reason": reason,
                    "service": self.service_name,
                },
            )

    def _generate_trace_id(self) -> str:
        """生成追踪 ID：规范的 W3C 形式（32 位十六进制），与保留的客户端 ID 同一形式"""
        return uuid.uuid4().hex

    def _generate_span_id(self) -> str:
        """生成 Span ID"""
        return uuid.uuid4().hex[:16]


# 全局追踪器实例
_global_tracer: Tracer | None = None


def get_tracer(service_name: str = "langchain-agent") -> Tracer:
    """获取全局追踪器"""
    global _global_tracer
    if _global_tracer is None:
        _global_tracer = Tracer(service_name)
    return _global_tracer


# ========== FastAPI 中间件 ==========


# A W3C trace id: 32 lowercase hex digits, not all zeroes.
_TRACE_ID = re.compile(r"(?!0{32}$)[0-9a-f]{32}")


def inbound_trace_id(*values: str | None) -> str | None:
    """A client's trace id, from ``X-Trace-ID`` or a ``traceparent``, only when it is a canonical
    W3C trace id; ``None`` for anything else, which never reaches a log line or an answer header
    (the rule ``X-Request-ID`` already follows)."""
    for value in values:
        candidate = value or ""
        if candidate.startswith("00-"):  # W3C traceparent 格式: 00-traceId-parentId-flags
            parts = candidate.split("-")
            candidate = parts[1] if len(parts) == 4 else ""
        if _TRACE_ID.fullmatch(candidate):
            return candidate
    return None


class TracingMiddleware:
    """
    追踪中间件

    为 FastAPI 应用添加请求追踪功能。
    """

    def __init__(
        self,
        service_name: str = "langchain-agent",
        tracer: Tracer | None = None,
        enable_trace_header: bool = True,
    ):
        self.service_name = service_name
        self.tracer = tracer or get_tracer(service_name)
        self.enable_trace_header = enable_trace_header

    async def __call__(self, request: Request, call_next) -> Response:
        """
        中间件处理

        Args:
            request: FastAPI 请求
            call_next: 下一个中间件/路由

        Returns:
            Response
        """
        # 获取或生成 Trace ID：客户端给的只有是规范的 W3C trace id 时才保留，否则换一个新的
        trace_id = (
            inbound_trace_id(request.headers.get("X-Trace-ID"), request.headers.get("traceparent"))
            or self.tracer._generate_trace_id()
        )

        # 开始追踪
        context = self.tracer.start_trace(
            trace_id=trace_id,
            span_name=f"{request.method} {request.url.path}",
            kind=SpanKind.SERVER,
            attributes={
                "http.method": request.method,
                # The path, never the full URL: a query string is the caller's text.
                "http.scheme": request.url.scheme,
                "http.host": request.url.hostname,
                "http.path": request.url.path,
                "user_agent": request.headers.get("user-agent", ""),
            },
        )

        # 设置请求状态
        request.state.trace_id = trace_id
        request.state.trace_context = context

        # 执行请求
        try:
            response = await call_next(request)

            # 更新 Span
            span = context.current_span or context.root_span
            self.tracer.end_span(
                span,
                status="ok",
                attributes={
                    "http.status_code": response.status_code,
                    "http.response_size": response.headers.get("content-length", "0"),
                },
            )

            # 添加追踪头
            if self.enable_trace_header:
                response.headers["X-Trace-ID"] = trace_id

                # W3C traceparent 格式
                parent_span_id = span.span_id
                response.headers["traceparent"] = f"00-{trace_id}-{parent_span_id}-01"

            return response

        except Exception as e:
            # 更新 Span（错误）
            span = context.current_span or context.root_span
            self.tracer.end_span(
                span,
                status="error",
                attributes={
                    "error.message": str(e),
                    "error.type": type(e).__name__,
                },
            )

            # 完成追踪
            self.tracer.finish_trace(trace_id)

            raise

        finally:
            # 完成追踪
            self.tracer.finish_trace(trace_id)


def add_tracing(
    app, service_name: str = "langchain-agent", enable_trace_header: bool = True
) -> TracingMiddleware:
    """
    为 FastAPI 应用添加追踪中间件

    Args:
        app: FastAPI 应用
        service_name: 服务名称
        enable_trace_header: 是否启用追踪头

    Returns:
        TracingMiddleware 实例

    Example:
        ```python
        from fastapi import FastAPI
        from tracing import add_tracing

        app = FastAPI()
        middleware = add_tracing(app)
        ```
    """
    middleware = TracingMiddleware(
        service_name=service_name, enable_trace_header=enable_trace_header
    )

    app.middleware("http")(middleware)

    # 添加追踪端点
    tracer = middleware.tracer

    @app.get("/_internal/trace_info")
    async def trace_info():
        """获取当前追踪信息"""
        trace_id = tracer.get_current_trace_id()
        if trace_id:
            context = tracer.get_trace_context(trace_id)
            return context.to_dict() if context else {"traceId": trace_id}
        return {"error": "No active trace"}

    return middleware
