# agents_memory

The Python code of agents-memory itself. It sits beside the vendored RAGFlow tree in
[`ragflow/`](../ragflow/UPSTREAM.md), which is upstream code we change as little as
possible.

| Folder | What it is |
| --- | --- |
| [platform/](platform/) | The platform API on port `8009`, the workspace gateway in front of RAGFlow's web pages, and the frozen agent-to-agent (A2A) relay |
| [memory/](memory/) | Agent memory and its Postgres store: the MCP server, the `am` command-line tool, database migrations and the Workbench web app |
| [auth/](auth/) | Shared access-key checks: the `sk_am_` key format, hashing, and how a key maps to a user and workspace |
| [claude-code-skills/](claude-code-skills/) | The agents-memory skill for Claude Code |
| [testing/](testing/) | The frozen A2A demo agent fleet and its skill list, used only by tests |
| [__init__.py](__init__.py) | Marks `agents_memory` as the Python package (the wheel ships only this package) |
