# platform

The platform API: the HTTP service that people's browsers and AI agents talk to. It runs
on port `8009` by default (`python -m agents_memory.platform`; set `AGENT_PORT` to change it).
It handles accounts, teams, access keys, the `/am/v1` API and MCP over HTTP. This folder
also holds the workspace gateway in front of RAGFlow's web pages, and the frozen
agent-to-agent (A2A) relay, which is not the product's A2A layer.

Some loggers still use the older name `langchain_agent`, so search logs for that name too.

| Files | What they do |
| --- | --- |
| [__main__.py](__main__.py) | Starts the app with uvicorn on `AGENT_PORT` (default `8009`) |
| [app.py](app.py) | Application and authenticated routes |
| `app_routes_*.py` | The `/am/v1` routes, one file per area: sign-in and accounts, access keys, teams, invites, datasets, and the assistant |
| [mcp_http.py](mcp_http.py) | The memory MCP tools over authenticated HTTP, mounted at `/am/v1/mcp/` |
| [auth/](auth/) | Checks the bearer credential on every route and limits repeated sign-in failures |
| [gateway/](gateway/) | Private same-origin RAGFlow UI and platform proxy (`gateway.app:create_app`) |
| [orchestrator.py](orchestrator.py) | The agent step behind `POST /agent`: recall memory, answer, and save the exchange back to memory |
| [agent_graph.py](agent_graph.py), [agent_budget.py](agent_budget.py) | Optional model-backed recall/respond/persist graph (its failure reasons, deadline and token usage in agent_budget.py); real-provider acceptance pending |
| [a2a_web.py](a2a_web.py) | Frozen relay to operator-configured peers of the private A2A 0.1 dialect ([record](../../docs/issues/2026-11-22-frozen-a2a-relay.md)) |
| [error_handlers.py](error_handlers.py) | Turns every failure into the one error envelope the API returns |
| [rate_limit.py](rate_limit.py), [rate_limit_buckets.py](rate_limit_buckets.py), [circuit_breaker.py](circuit_breaker.py) | Request rate limits and a circuit breaker. Forwarded client addresses are trusted only from listed proxies. |
| [tracing.py](tracing.py), [tracing_models.py](tracing_models.py) | Trace and span ids for requests, kept in process; nothing is exported to an outside service |
| [__init__.py](__init__.py) | Package marker |
| `test_*.py` | Tests for the routes, auth, orchestrator and MCP over HTTP; their shared helpers live in [tests/_support/](../../tests/_support/) |
