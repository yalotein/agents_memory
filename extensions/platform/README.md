# platform

The platform API on :8009 (`python -m extensions.platform`), the workspace gateway and A2A. Loggers keep the `langchain_agent` name.

| Path | What it is |
| --- | --- |
| [auth/](auth/) | Folder |
| [gateway/](gateway/) | Private same-origin RAGFlow UI and platform proxy (`gateway.app:create_app`) |
| [__init__.py](__init__.py) | File |
| [__main__.py](__main__.py) | File |
| [app.py](app.py) | Application and authenticated routes |
| [agent_graph.py](agent_graph.py) | Optional model-backed recall/respond/persist graph; real-provider acceptance pending |
| [a2a_web.py](a2a_web.py) | Authenticated Workbench gateway for operator-configured A2A peers |
| [error_handlers.py](error_handlers.py) | File |
| [orchestrator.py](orchestrator.py) | File |
| [rate_limit.py](rate_limit.py) | File |
| [test_orchestrator.py](test_orchestrator.py) | File |
| [test_provision_key.py](test_provision_key.py) | File |
| [tracing.py](tracing.py) | File |
