# MCP SUBTREE

## OVERVIEW
`mcp/` contains MCP server/client code. Server currently supports both legacy SSE and streamable-http transports.

## WHERE TO LOOK
- MCP server: `mcp/server/server.py`
- Client examples/tests: `mcp/client/*.py`
- Related runtime integration: `rag/utils/mcp_tool_call_conn.py`

## CONVENTIONS
- Prefer streamable-http for new integrations; treat SSE as legacy compatibility.
- Keep tool schemas and server-side validation aligned when adding/changing tools.
- Respect launch mode constraints (`self-host` vs `host`) in CLI options.

## ANTI-PATTERNS
- Do not enable destructive tool paths by default.
- Do not break auth header propagation conventions for host mode.
- Do not add transport-specific assumptions into generic tool handlers.

## COMMANDS
```bash
python mcp/server/server.py --help
python mcp/client/streamable_http_client.py
python mcp/client/integration_test.py
```

## NOTES
- Keep transport deprecation messaging clear when touching SSE-related code.
- `mcp/server/server.py` is monolithic; prefer minimal, well-scoped edits and regression checks.
