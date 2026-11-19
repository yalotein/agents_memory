"""
Tracer context-leak regression test (P5 reliability).

``Tracer._context`` maps active ``trace_id`` -> ``TraceContext``. Traces that are
auto-created (for example by ``Tracer.start_span``) and never finished would grow
it without bound, so ``_context`` is a bounded LRU map (``max_active_traces``)
that evicts the oldest entries once the bound is exceeded.
"""

import importlib

_tracing = importlib.import_module("extensions.custom_services.langchain_agent.tracing")

Tracer = _tracing.Tracer

N = 200


def _fresh_tracer(**kwargs):
    """A standalone Tracer installed as the module-global singleton.

    Reset the global tracer and the context vars to a known state for
    deterministic asserts.
    """
    tracer = Tracer(service_name="leak-test", **kwargs)
    _tracing._global_tracer = tracer
    # The context var may still hold a (finished) trace id from a prior test.
    _tracing.trace_id_context.set("")
    _tracing.span_id_context.set("")
    _tracing.parent_span_id_context.set(None)
    return tracer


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
