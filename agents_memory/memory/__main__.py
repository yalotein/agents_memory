"""``python -m agents_memory.memory`` runs the ``am`` CLI; the stdio MCP server is ``am mcp serve``.

Bare, it prints the command tree (contract section 5: ``mcp serve`` replaces
``python -m agents_memory.memory`` as the stdio launcher).
"""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
