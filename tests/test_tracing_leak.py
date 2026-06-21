"""
Tracer context-leak regression tests (P5 reliability).

Background
----------
``Tracer._context`` maps active ``trace_id`` -> ``TraceContext``. The ``@traced``
decorator (and ``Tracer.start_span``) auto-create a trace context when no trace
is active, but historically never called ``finish_trace`` — only the FastAPI
middleware path cleaned up. As a result, every decorated call at the top of a
context grew ``_context`` without bound (rel-tracer-context-leak).

These tests assert that calling a ``@traced`` function ``N`` times does NOT make
``_context`` grow ~``N``: it stays bounded. Two mechanisms are exercised:

  1. The ``@traced`` decorator finishes any trace it auto-created.
  2. ``_context`` is a bounded LRU map (``max_active_traces``) that evicts the
     oldest entries as a backstop.

Tests are async (pyproject sets ``asyncio_mode = "auto"``); a sync case is
exercised inside an async test via a thread-free direct call.
"""

import importlib

import pytest

_tracing = importlib.import_module(
    "extensions.custom_services.langchain_agent.tracing"
)

Tracer = _tracing.Tracer
traced = _tracing.traced

N = 200


def _fresh_tracer(**kwargs):
    """A standalone Tracer that the @traced decorator will use via get_tracer().

    ``traced`` resolves the global tracer through ``get_tracer()``, so we reset
    the module-global singleton to a known instance for deterministic asserts.
    """
    tracer = Tracer(service_name="leak-test", **kwargs)
    _tracing._global_tracer = tracer
    # The context var may still hold a (finished) trace id from a prior test;
    # clear it so the first decorated call is treated as a trace owner.
    _tracing.trace_id_context.set("")
    _tracing.span_id_context.set("")
    _tracing.parent_span_id_context.set(None)
    return tracer


# --------------------------------------------------------------------------- #
# async decorated function does not leak                                       #
# --------------------------------------------------------------------------- #

async def test_async_traced_does_not_leak_context():
    tracer = _fresh_tracer()

    @traced(name="async_op")
    async def op(x: int) -> int:
        return x + 1

    for i in range(N):
        # Each call runs as its own awaited coroutine in this task. Reset the
        # context var between calls so each call is a fresh top-level trace
        # owner (mirrors independent request handling / independent entrypoints).
        _tracing.trace_id_context.set("")
        assert await op(i) == i + 1

    assert len(tracer._context) <= 1, (
        f"_context grew to {len(tracer._context)} after {N} decorated calls; "
        "expected the @traced decorator to finish auto-created traces"
    )


# --------------------------------------------------------------------------- #
# sync decorated function does not leak                                        #
# --------------------------------------------------------------------------- #

async def test_sync_traced_does_not_leak_context():
    tracer = _fresh_tracer()

    @traced(name="sync_op")
    def op(x: int) -> int:
        return x * 2

    for i in range(N):
        _tracing.trace_id_context.set("")
        assert op(i) == i * 2

    assert len(tracer._context) <= 1, (
        f"_context grew to {len(tracer._context)} after {N} sync decorated calls"
    )


# --------------------------------------------------------------------------- #
# decorated call that raises still cleans up                                   #
# --------------------------------------------------------------------------- #

async def test_traced_cleans_up_on_exception():
    tracer = _fresh_tracer()

    @traced(name="boom")
    async def boom():
        raise ValueError("kaboom")

    for _ in range(N):
        _tracing.trace_id_context.set("")
        with pytest.raises(ValueError):
            await boom()

    assert len(tracer._context) <= 1, (
        f"_context grew to {len(tracer._context)} after {N} failing calls"
    )


# --------------------------------------------------------------------------- #
# bounded LRU backstop: even unfinished start_trace calls stay bounded        #
# --------------------------------------------------------------------------- #

async def test_context_is_bounded_lru_even_without_finish():
    """Directly start many traces without finishing — the LRU bound caps size."""
    bound = 16
    tracer = _fresh_tracer(max_active_traces=bound)

    for _ in range(N):
        # start_trace inserts into _context and is intentionally never finished.
        tracer.start_trace(span_name="orphan")

    assert len(tracer._context) <= bound, (
        f"_context grew to {len(tracer._context)}; expected <= {bound} (LRU bound)"
    )
