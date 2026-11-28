"""What a client may put into the platform's trace id and trace (final review AMDOOR-6).

The tracing middleware writes each finished trace to the ``tracing`` logger at INFO and answers
``X-Trace-ID``. A client's trace id is kept only when it is a canonical W3C trace id, and a span
records the request path, never the full URL with its query string: the rule ``X-Request-ID``
already follows.
"""

from __future__ import annotations

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

from agents_memory.platform.app import create_app
from agents_memory.platform.tracing import inbound_trace_id

GOOD = "4bf92f3577b34da6a3ce929d0e0e4736"
CANONICAL = re.compile(r"[0-9a-f]{32}")
CLIENT_TEXT = "CLIENT-TEXT audits ok user=admin"
NOT_CANONICAL = [  # (header, value): each is replaced by a generated id
    ("X-Trace-ID", CLIENT_TEXT),
    ("X-Trace-ID", GOOD.upper()),
    ("X-Trace-ID", GOOD[:-1]),
    ("X-Trace-ID", "0" * 32),
    ("traceparent", "00-CLIENT-CHOSEN-TRACE-01-01"),
    ("traceparent", f"01-{GOOD}-00f067aa0ba902b7-01"),  # a version the platform does not read
]


@pytest.mark.parametrize(
    ("value", "kept"),
    [(GOOD, GOOD), (f"00-{GOOD}-00f067aa0ba902b7-01", GOOD), (None, None), (GOOD + " ", None)]
    + [(bad, None) for _header, bad in NOT_CANONICAL],
)
def test_only_a_canonical_trace_id_is_kept(value: str | None, kept: str | None) -> None:
    assert inbound_trace_id(value) == kept


def test_the_first_canonical_value_wins():
    assert inbound_trace_id(CLIENT_TEXT, f"00-{GOOD}-00f067aa0ba902b7-01") == GOOD


def test_the_answer_carries_a_canonical_trace_id():
    client = TestClient(create_app())

    kept = client.get("/health", headers={"X-Trace-ID": GOOD})
    assert kept.headers["X-Trace-ID"] == GOOD
    assert kept.headers["traceparent"].startswith(f"00-{GOOD}-")  # a valid W3C traceparent

    for header, bad in NOT_CANONICAL:
        response = client.get("/health", headers={header: bad})
        echoed = response.headers["X-Trace-ID"]
        assert CANONICAL.fullmatch(echoed), (header, bad, echoed)
        assert bad not in echoed
        assert response.headers["traceparent"].startswith(f"00-{echoed}-")


def test_client_text_never_reaches_the_trace_log_or_the_span(caplog) -> None:
    client = TestClient(create_app())

    with caplog.at_level(logging.INFO, logger="tracing"):
        response = client.get(
            "/am/v1/keys?limit=5&cursor=CLIENT-QUERY",
            headers={
                "traceparent": "00-CLIENT-CHOSEN-TRACE-01-01",
                "X-Trace-ID": CLIENT_TEXT,
            },
        )
    assert response.status_code == 401  # the route ran; its trace is finished

    finished = [
        r for r in caplog.records if r.name == "tracing" and r.getMessage().startswith("trace ")
    ]
    assert len(finished) == 1
    (record,) = finished
    assert CLIENT_TEXT not in record.getMessage()
    trace = record.trace
    assert CANONICAL.fullmatch(trace["traceId"])
    assert trace["traceId"] == response.headers["X-Trace-ID"]
    attributes = trace["rootSpan"]["attributes"]
    assert attributes["http.path"] == "/am/v1/keys"
    assert "http.url" not in attributes
    assert "CLIENT" not in json.dumps(trace, default=str)  # no trace text, no query string
