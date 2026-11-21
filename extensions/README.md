# extensions

Memory, auth, A2A, and the demo agent that sit beside the vendored RAGFlow tree.

| Path | What it is |
| --- | --- |
| [auth/](auth/) | The `sk_am_` API-key seam (key format, hashing, principal resolution) |
| [claude-code-skills/](claude-code-skills/) | The agents-memory Skill for Claude Code |
| [platform/](platform/) | Platform API on :8009, workspace gateway, A2A |
| [memory/](memory/) | The MCP server, repository, migrations, `am` CLI and Workbench assets |
| [testing/](testing/) | The A2A demo agent fleet and its skill contract |
| [__init__.py](__init__.py) | Package marker for `extensions` |
