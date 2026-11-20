# tests

Tests for the memory wedge, extensions, and security checks.

| Path | What it is |
| --- | --- |
| [test_web_gateway.py](test_web_gateway.py) | SPA/API routing, caller-only authentication, repeated cookies and static path boundary |
| [test_agent_graph.py](test_agent_graph.py) | Optional graph scope ownership, citation boundaries and provider failures without paid calls |
| [test_memory_web_api.py](test_memory_web_api.py) | Browser transport authentication, no operator-key substitution, body limits and static asset boundary |
| [test_platform_deploy.py](test_platform_deploy.py) | Bootstrap preserves existing secrets, is repeatable and rejects weak/symlinked configuration |
| [acceptance/](acceptance/) | Hermetic tests of the live acceptance suite kit (`scripts/acceptance/`) and the guard that keeps the retired live gates out of the tree |
| [_support/](_support/) | Import-path helpers shared by tests; on the pytest `pythonpath` |
| [test_repository_layout.py](test_repository_layout.py) | Folder hygiene and the 500-line product-file guard |
| [test_docs_cli_examples.py](test_docs_cli_examples.py) | Every documented `am` command parses and every tool name in the docs is a registry name (old names only as deprecated aliases) |
| [extensions/](extensions/) | Folder |
| [security/](security/) | Folder |
| [test_auth_app.py](test_auth_app.py) | File |
| [test_auth_lib.py](test_auth_lib.py) | File |
| [test_error_envelope.py](test_error_envelope.py) | File |
| [test_migrate_packaging.py](test_migrate_packaging.py) | File |
| [test_orchestrator_slice_e2e.py](test_orchestrator_slice_e2e.py) | File |
| [test_principal.py](test_principal.py) | File |
| [test_real_a2a.py](test_real_a2a.py) | File |
| [test_tracing_leak.py](test_tracing_leak.py) | File |

## Database-backed tests

Pytest never inherits writable memory database credentials from `secrets.env`.
Database-backed tests skip unless `AGENTS_MEMORY_TEST_QA_DSN` explicitly names a
loopback PostgreSQL database whose name contains `qa` or `test`. The root pytest
policy binds `AGENTS_MEMORY_DSN` to that QA target and, when migrations are
configured, requires the migration DSN to use the same loopback host, port, and
database. Do not point this marker at the normal server or a production/shared
database. CI provisions a fresh `agents_memory_qa` service and sets the marker;
for local reproduction, follow [`run_memory_gates.sh`](../scripts/ci/run_memory_gates.sh)
with a disposable database.
