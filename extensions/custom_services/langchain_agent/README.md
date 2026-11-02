# langchain_agent

LangChain agent service and its auth helpers.

| Path | What it is |
| --- | --- |
| [auth/](auth/) | Folder |
| [__init__.py](__init__.py) | File |
| [__main__.py](__main__.py) | File |
| [app.py](app.py) | Application and authenticated routes |
| [agent_graph.py](agent_graph.py) | Optional model-backed recall/respond/persist graph; real-provider acceptance pending |
| [ragflow_mcp.py](ragflow_mcp.py) | Tenant-bound, read-only RAGFlow MCP retrieval adapter |
| [web_admin.py](web_admin.py) | Membership and retention management routes |
| [a2a_web.py](a2a_web.py) | Authenticated Workbench gateway for operator-configured A2A peers |
| [web_gateway.py](web_gateway.py) | Private same-origin RAGFlow UI and platform proxy |
| [error_handlers.py](error_handlers.py) | File |
| [orchestrator.py](orchestrator.py) | File |
| [rate_limit.py](rate_limit.py) | File |
| [test_orchestrator.py](test_orchestrator.py) | File |
| [test_provision_key.py](test_provision_key.py) | File |
| [tracing.py](tracing.py) | File |
| [unified_cache.py](unified_cache.py) | File |
