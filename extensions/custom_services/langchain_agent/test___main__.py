"""Unit tests for the front-door entry point (``__main__.main``).

SEC-01: the agent brokers ``/login`` passwords and ``/provision-key`` plaintext
keys over HTTP with no TLS at the socket layer, so the default bind must be
loopback-only. ``AGENT_HOST`` remains the explicit opt-in for other binds, and
an off-loopback bind must log a WARNING. ``uvicorn.run`` and ``create_app``
stay mocked here — these tests never bind a socket.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock

import pytest

from extensions.custom_services.langchain_agent import __main__ as main_mod

AGENT_LOGGER = "langchain_agent"


@pytest.fixture
def bind_mocks(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Mock the socket bind and app construction; return the ``uvicorn.run`` mock.

    Both must be patched in EVERY test: unpatched, ``main()`` really serves.
    """
    run_mock = Mock()
    monkeypatch.setattr("uvicorn.run", run_mock)
    monkeypatch.setattr(
        "extensions.custom_services.langchain_agent.app.create_app",
        Mock(return_value=Mock()),
    )
    monkeypatch.delenv("AGENT_HOST", raising=False)
    monkeypatch.delenv("AGENT_PORT", raising=False)
    return run_mock


@pytest.fixture
def served(bind_mocks: Mock) -> Mock:
    """Run ``main()`` once with the bind mocked; return the ``uvicorn.run`` mock."""
    main_mod.main()
    return bind_mocks


def test_default_host_is_loopback(served: Mock, caplog: pytest.LogCaptureFixture) -> None:
    assert served.call_args.kwargs["host"] == "127.0.0.1"
    assert served.call_args.kwargs["port"] == main_mod.DEFAULT_PORT
    # A loopback default bind is not an exposure: no WARNING may fire.
    assert not [
        r for r in caplog.records if r.levelno >= logging.WARNING
    ], "loopback default bind must not warn"


def test_agent_host_override_honored(
    monkeypatch: pytest.MonkeyPatch, served: Mock
) -> None:
    monkeypatch.setenv("AGENT_HOST", "192.168.1.50")
    main_mod.main()
    assert served.call_args.kwargs["host"] == "192.168.1.50"


def test_invalid_agent_port_falls_back(
    monkeypatch: pytest.MonkeyPatch, served: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("AGENT_PORT", "not-a-port")
    with caplog.at_level(logging.WARNING, logger=AGENT_LOGGER):
        main_mod.main()
    assert served.call_args.kwargs["port"] == main_mod.DEFAULT_PORT
    assert any(
        "invalid AGENT_PORT" in r.getMessage()
        for r in caplog.records
        if r.name == AGENT_LOGGER and r.levelno >= logging.WARNING
    )


def test_off_loopback_bind_warns(
    monkeypatch: pytest.MonkeyPatch,
    bind_mocks: Mock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AGENT_HOST", "0.0.0.0")
    with caplog.at_level(logging.WARNING, logger=AGENT_LOGGER):
        main_mod.main()
    assert bind_mocks.call_args.kwargs["host"] == "0.0.0.0"
    warnings = [
        r
        for r in caplog.records
        if r.name == AGENT_LOGGER and r.levelno >= logging.WARNING
    ]
    assert any("reachable off-host" in r.getMessage() for r in warnings), (
        "binding a non-loopback host must warn about plaintext off-host exposure"
    )


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_loopback_variants_do_not_warn(
    monkeypatch: pytest.MonkeyPatch,
    served: Mock,
    caplog: pytest.LogCaptureFixture,
    host: str,
) -> None:
    monkeypatch.setenv("AGENT_HOST", host)
    with caplog.at_level(logging.WARNING, logger=AGENT_LOGGER):
        main_mod.main()
    assert served.call_args.kwargs["host"] == host
    assert not [
        r
        for r in caplog.records
        if r.name == AGENT_LOGGER and r.levelno >= logging.WARNING
    ], f"{host} is loopback and must not warn"
