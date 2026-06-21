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
  以防止被装饰器/中间件自动创建却未显式 finish 的 trace 无限累积。
"""

import asyncio
import contextvars
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional
from functools import wraps

from fastapi import Request, Response


logger = logging.getLogger("tracing")

# 活跃 trace 上下文映射的最大条目数。超出后按 LRU 淘汰最旧的条目，
# 避免自动创建但未 finish 的 trace 导致 _context 无界增长。
DEFAULT_MAX_ACTIVE_TRACES = 1024


# ========== 追踪上下文 ==========

# 上下文变量（用于在异步调用间传递追踪信息）
trace_id_context: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
span_id_context: contextvars.ContextVar[str] = contextvars.ContextVar("span_id", default="")
parent_span_id_context: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("parent_span_id", default=None)


class SpanKind(str, Enum):
    """Span 类型"""
    SERVER = "server"
    CLIENT = "client"
    PRODUCER = "producer"
    CONSUMER = "consumer"
    INTERNAL = "internal"


@dataclass
class Span:
    """
    追踪 Span

    表示一个操作的时间跨度。
    """
    trace_id: str
    span_id: str
    parent_span_id: Optional[str] = None
    name: str = ""
    kind: SpanKind = SpanKind.INTERNAL
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    status: str = "ok"  # ok, error
    attributes: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float | None:
        """获取持续时间（毫秒）"""
        if self.end_time is None:
            return None
        return (self.end_time - self.start_time) * 1000

    def to_dict(self) -> dict[str, Any]:
        """转换为字典"""
        return {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "parentSpanId": self.parent_span_id,
            "name": self.name,
            "kind": self.kind.value,
            "startTime": self.start_time,
            "endTime": self.end_time,
            "duration": self.duration,
            "status": self.status,
            "attributes": self.attributes,
            "events": self.events,
        }


@dataclass
class TraceContext:
    """
    追踪上下文

    包含当前请求的所有追踪信息。
    """
    trace_id: str
    root_span: Span
    current_span: Span | None = None
    spans: list[Span] = field(default_factory=list)
    baggage: dict[str, str] = field(default_factory=dict)

    def add_span(self, span: Span) -> None:
        """添加 Span"""
        self.spans.append(span)
        self.current_span = span

    def to_dict(self) -> dict[str, Any]:
        """转换为字典"""
        return {
            "traceId": self.trace_id,
            "rootSpan": self.root_span.to_dict() if self.root_span else None,
            "currentSpan": self.current_span.to_dict() if self.current_span else None,
            "spanCount": len(self.spans),
            "baggage": self.baggage,
        }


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
        # @traced decorator / start_span) that are never explicitly finished
        # would otherwise grow this map without limit; the bound evicts the
        # oldest entries once max_active_traces is exceeded.
        self._context: "OrderedDict[str, TraceContext]" = OrderedDict()

    def start_trace(
        self,
        trace_id: str | None = None,
        span_name: str = "request",
        kind: SpanKind = SpanKind.SERVER,
        attributes: dict[str, Any] | None = None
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
            attributes=attributes or {}
        )

        context = TraceContext(
            trace_id=trace_id,
            root_span=root_span,
            current_span=root_span
        )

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
            old_trace_id, old_context = self._context.popitem(last=False)
            # 视作隐式完成：补齐 end_time 并发出结构化记录。
            self._emit_finished_trace(old_context, reason="evicted")

    def start_span(
        self,
        name: str,
        kind: SpanKind = SpanKind.INTERNAL,
        parent_span_id: str | None = None,
        attributes: dict[str, Any] | None = None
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
            attributes=attributes or {}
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
        self,
        span: Span,
        status: str = "ok",
        attributes: dict[str, Any] | None = None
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
        if context and context.root_span:
            if context.root_span.end_time is None:
                self.end_span(context.root_span)
        if context is not None:
            self._emit_finished_trace(context, reason="finished")
        return context

    def _emit_finished_trace(self, context: TraceContext, *, reason: str) -> None:
        """通过 logger 以结构化记录发出已完成的 trace（in-memory only，无 OTel 导出）。"""
        root = context.root_span
        if root is not None and root.end_time is None:
            self.end_span(root)
        try:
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
        except Exception:  # pragma: no cover - logging must never break tracing
            pass

    def _generate_trace_id(self) -> str:
        """生成追踪 ID"""
        return str(uuid.uuid4())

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


# ========== 装饰器 ==========

def traced(
    name: str | None = None,
    kind: SpanKind = SpanKind.INTERNAL
):
    """
    追踪装饰器

    Args:
        name: Span 名称（默认使用函数名）
        kind: Span 类型

    Example:
        @traced(name="database_query")
        async def fetch_data():
            ...
    """
    def decorator(func: Callable):
        span_name = name or func.__name__

        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            tracer = get_tracer()
            # 若当前没有活跃 trace，start_span 会隐式创建一个。此时本装饰器
            # 拥有该 trace，需在结束时 finish_trace，避免 _context 泄漏。
            owns_trace = not trace_id_context.get()
            span = tracer.start_span(span_name, kind=kind)

            try:
                result = await func(*args, **kwargs)
                tracer.end_span(span, status="ok")
                return result
            except Exception as e:
                tracer.end_span(span, status="error", attributes={"error": str(e)})
                raise
            finally:
                if owns_trace:
                    tracer.finish_trace(span.trace_id)

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            tracer = get_tracer()
            owns_trace = not trace_id_context.get()
            span = tracer.start_span(span_name, kind=kind)

            try:
                result = func(*args, **kwargs)
                tracer.end_span(span, status="ok")
                return result
            except Exception as e:
                tracer.end_span(span, status="error", attributes={"error": str(e)})
                raise
            finally:
                if owns_trace:
                    tracer.finish_trace(span.trace_id)

        # 根据函数类型返回对应的包装器
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper

    return decorator


# ========== FastAPI 中间件 ==========

class TracingMiddleware:
    """
    追踪中间件

    为 FastAPI 应用添加请求追踪功能。
    """

    def __init__(
        self,
        service_name: str = "langchain-agent",
        tracer: Tracer | None = None,
        enable_trace_header: bool = True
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
        # 获取或生成 Trace ID
        trace_id = request.headers.get("X-Trace-ID") or request.headers.get("traceparent")

        if trace_id and trace_id.startswith("00-"):
            # W3C traceparent 格式: 00-traceId-parentId-flags
            parts = trace_id.split("-")
            if len(parts) >= 2:
                trace_id = parts[1]

        if not trace_id:
            trace_id = self.tracer._generate_trace_id()

        # 开始追踪
        context = self.tracer.start_trace(
            trace_id=trace_id,
            span_name=f"{request.method} {request.url.path}",
            kind=SpanKind.SERVER,
            attributes={
                "http.method": request.method,
                "http.url": str(request.url),
                "http.scheme": request.url.scheme,
                "http.host": request.url.hostname,
                "http.path": request.url.path,
                "user_agent": request.headers.get("user-agent", ""),
            }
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
                }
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
                }
            )

            # 完成追踪
            self.tracer.finish_trace(trace_id)

            raise

        finally:
            # 完成追踪
            self.tracer.finish_trace(trace_id)


def add_tracing(
    app,
    service_name: str = "langchain-agent",
    enable_trace_header: bool = True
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
        service_name=service_name,
        enable_trace_header=enable_trace_header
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


# ========== 上下文管理器 ==========

class span:
    """
    Span 上下文管理器

    Example:
        with span("database_query") as s:
            result = await db.execute(query)
    """

    def __init__(
        self,
        name: str,
        kind: SpanKind = SpanKind.INTERNAL,
        attributes: dict[str, Any] | None = None
    ):
        self.name = name
        self.kind = kind
        self.attributes = attributes
        self.tracer = get_tracer()
        self._span: Span | None = None

    def __enter__(self):
        self._span = self.tracer.start_span(
            self.name,
            kind=self.kind,
            attributes=self.attributes
        )
        return self._span

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._span:
            status = "ok" if exc_type is None else "error"
            attrs = {}
            if exc_type:
                attrs["error"] = str(exc_val)
            self.tracer.end_span(self._span, status=status, attributes=attrs)
        return False


class async_span(span):
    """异步 Span 上下文管理器"""

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return self.__exit__(exc_type, exc_val, exc_tb)


# ========== 测试 ==========

async def main():
    """测试追踪功能"""
    print("=" * 70)
    print("🧪 追踪功能测试")
    print("=" * 70)

    tracer = get_tracer("test-service")

    # 测试基本追踪
    print("\n1. 基本追踪测试")
    context = tracer.start_trace(
        span_name="test_request",
        attributes={"test": "value"}
    )

    # 创建子 Span
    span1 = tracer.start_span("database_query", kind=SpanKind.CLIENT)
    await asyncio.sleep(0.1)
    tracer.end_span(span1, status="ok", attributes={"rows": 10})

    span2 = tracer.start_span("cache_lookup", kind=SpanKind.INTERNAL)
    await asyncio.sleep(0.05)
    tracer.end_span(span2, status="ok", attributes={"hit": True})

    # 完成追踪
    finished = tracer.finish_trace(context.trace_id)

    print(f"  Trace ID: {finished.trace_id}")
    print(f"  Span 数量: {len(finished.spans)}")
    print(f"  Root Span 持续时间: {finished.root_span.duration:.2f}ms")

    for s in finished.spans:
        print(f"    - {s.name}: {s.duration:.2f}ms ({s.status})")

    # 测试装饰器
    print("\n2. 装饰器测试")

    @traced(name="test_function")
    async def test_function(x: int) -> int:
        await asyncio.sleep(0.01)
        return x * 2

    result = await test_function(5)
    print(f"  结果: {result}")

    # 测试上下文管理器
    print("\n3. 上下文管理器测试")

    async with async_span("manual_span") as s:
        await asyncio.sleep(0.02)
        s.attributes["custom"] = "value"

    print("  Span 完成")

    print("\n" + "=" * 70)
    print("✅ 追踪功能测试完成")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
