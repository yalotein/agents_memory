"""Span and trace-context data models (moved out of ``tracing``)."""

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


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
    parent_span_id: str | None = None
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
