"""``python -m extensions.memory`` — run the memory MCP server (T4).

Delegates to :func:`extensions.memory.server.main`, which builds the FastMCP
server from the environment (am_app DSN via ``AGENTS_MEMORY_DSN``) and serves it
over stdio. Kept as a thin shim so the importable server factory
(``build_server``) stays test-friendly and side-effect-free at import time.
"""

from __future__ import annotations

from .server import main

if __name__ == "__main__":
    main()
