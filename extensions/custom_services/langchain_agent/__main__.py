"""Run the orchestrator front door.

    python -m extensions.custom_services.langchain_agent

Serves the :func:`app.create_app` FastAPI app via uvicorn. The port is read
from ``AGENT_PORT`` (default ``8009`` — the port this repo's agent actually
runs on; design docs say 8008). Host defaults to loopback (``127.0.0.1``) and
can be overridden with ``AGENT_HOST``. The deploy is plaintext HTTP with no
TLS or socket-layer auth, so a non-loopback bind logs a WARNING that the
agent is reachable off-host.

Importing ``app`` does not require any environment; configuration is read by the
routes at request time, so this entry point only needs ``AGENT_PORT`` /
``AGENT_HOST`` to bind the socket.
"""

from __future__ import annotations

import logging
import os

DEFAULT_PORT = 8009
DEFAULT_HOST = "127.0.0.1"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _port() -> int:
    """Resolve the bind port from ``AGENT_PORT`` (default 8009)."""
    raw = os.environ.get("AGENT_PORT")
    if raw is None or not raw.strip():
        return DEFAULT_PORT
    try:
        return int(raw)
    except ValueError:
        logging.getLogger("langchain_agent").warning(
            "invalid AGENT_PORT=%r; falling back to %d", raw, DEFAULT_PORT
        )
        return DEFAULT_PORT


def main() -> None:
    """Construct the app and serve it with uvicorn."""
    import uvicorn

    from .app import create_app

    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("langchain_agent")
    host = os.environ.get("AGENT_HOST", DEFAULT_HOST)
    port = _port()
    if host not in _LOOPBACK_HOSTS:
        logger.warning(
            "AGENT_HOST=%s is not loopback: the agent is reachable off-host "
            "over plaintext HTTP with no TLS or auth at the socket layer; "
            "bind 127.0.0.1 unless a TLS-terminating proxy protects it",
            host,
        )
    logger.info("serving orchestrator on %s:%d", host, port)
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":
    main()
