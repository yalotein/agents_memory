"""Run the orchestrator front door.

    python -m extensions.custom_services.langchain_agent

Serves the :func:`app.create_app` FastAPI app via uvicorn. The port is read
from ``AGENT_PORT`` (default ``8009`` — the port this repo's agent actually
runs on; design docs say 8008). Host defaults to ``0.0.0.0`` and can be
overridden with ``AGENT_HOST``.

Importing ``app`` does not require any environment; configuration is read by the
routes at request time, so this entry point only needs ``AGENT_PORT`` /
``AGENT_HOST`` to bind the socket.
"""

from __future__ import annotations

import logging
import os

DEFAULT_PORT = 8009
DEFAULT_HOST = "0.0.0.0"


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
    import uvicorn  # noqa: PLC0415 - imported lazily so app stays importable without uvicorn

    from .app import create_app

    logging.basicConfig(level=logging.INFO)
    host = os.environ.get("AGENT_HOST", DEFAULT_HOST)
    port = _port()
    logging.getLogger("langchain_agent").info("serving orchestrator on %s:%d", host, port)
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":
    main()
