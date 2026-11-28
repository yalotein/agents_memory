# tests

Tests that cover more than one package: the platform API, the gateway, security and
deployment checks, and docs that must match the code. Unit tests for one package live next
to it (for example `agents_memory/memory/test_*.py`).

Run them from the repository root:

```bash
pytest                       # every test path in pyproject.toml
pytest tests                 # only this folder
```

Tests that need a database, a live RAGFlow or a browser skip themselves when that service
is not set up. The section below explains the database rule.

## What is inside

| Files | What they cover |
| --- | --- |
| [test_api_v1.py](test_api_v1.py), [test_api_v1_auth.py](test_api_v1_auth.py), [test_auth_app.py](test_auth_app.py), [test_auth_app_apikey.py](test_auth_app_apikey.py), [test_principal.py](test_principal.py), [test_no_supabase.py](test_no_supabase.py) | The `/am/v1` API, sign-in, access keys and how a key maps to a user and workspace |
| [test_aliases_removed.py](test_aliases_removed.py) | The old 0.2 routes, fields and error codes stay removed |
| [test_error_catalog.py](test_error_catalog.py), [test_error_envelope.py](test_error_envelope.py) | The one error catalog and the error shape every API failure returns |
| [test_rate_limit.py](test_rate_limit.py), [test_rate_limit_client_ip.py](test_rate_limit_client_ip.py), [test_rate_limit_proxies.py](test_rate_limit_proxies.py), [test_tracing_leak.py](test_tracing_leak.py) | Rate limits, trusted proxies and request tracing |
| [test_web_gateway.py](test_web_gateway.py) | SPA/API routing, caller-only authentication, repeated cookies and static path boundary |
| `test_web_gateway_*.py`, `test_gateway_*.py` | The workspace gateway in front of RAGFlow: sessions, identity, route policy, per-workspace tenants, datasets and owner markers |
| [test_memory_web_api.py](test_memory_web_api.py) | Browser transport authentication, no operator-key substitution, body limits and static asset boundary |
| [test_memory_web_i18n.py](test_memory_web_i18n.py) | The Workbench's English and Chinese text and its JavaScript modules |
| [test_memory_web_render.py](test_memory_web_render.py), [test_memory_web_workbench.py](test_memory_web_workbench.py) | The Workbench's router and screens under node with a DOM stub (no browser) |
| [test_rls_call_sites.py](test_rls_call_sites.py), [test_rls_platform.py](test_rls_platform.py) | Every connection to the memory store goes through row-level security |
| [test_agent_graph.py](test_agent_graph.py) | Optional graph scope ownership, citation boundaries and provider failures without paid calls |
| [test_orchestrator_slice_e2e.py](test_orchestrator_slice_e2e.py), [test_orchestrator_slice_e2e_keys.py](test_orchestrator_slice_e2e_keys.py) | `POST /agent` saves memory and recalls it on the next call |
| [test_a2a_boundary.py](test_a2a_boundary.py), [test_demo_chat_auth.py](test_demo_chat_auth.py) | A2A demo keys never work on the memory API, and each demo agent requires its own key |
| [test_real_a2a.py](test_real_a2a.py) | A live check of the A2A fleet; start `deploy/docker-compose.test.yml` first |
| [test_cli_auth_e2e.py](test_cli_auth_e2e.py), [test_chat_session_store.py](test_chat_session_store.py) | `am` sign-in and key lifecycle against a real API, and the chat client's saved session id |
| [test_platform_deploy.py](test_platform_deploy.py) | Bootstrap preserves existing secrets, is repeatable and rejects weak/symlinked configuration |
| [test_provision_postgres.py](test_provision_postgres.py), [test_migrate_packaging.py](test_migrate_packaging.py), [test_require_db_hook.py](test_require_db_hook.py) | Database setup, that migrations ship with the installed package, and the rule that turns database skips into failures in the gates |
| [test_compose_env.py](test_compose_env.py), [test_secrets_derivation.py](test_secrets_derivation.py), [test_render_native_conf.py](test_render_native_conf.py), [test_d05_runbook_mock.py](test_d05_runbook_mock.py) | Settings: every compose variable is in `config/secrets.env.example`, derived keys, the rendered RAGFlow config, and the documented backup and restore commands |
| [test_vendored_ragflow.py](test_vendored_ragflow.py), [test_ragflow_mcp_schema.py](test_ragflow_mcp_schema.py), [test_fresh_tenant.py](test_fresh_tenant.py), [test_partial_document_fail.py](test_partial_document_fail.py), [test_mineru_env_retired.py](test_mineru_env_retired.py), [test_docmind_provisioning.py](test_docmind_provisioning.py), [test_check_tenant_models.py](test_check_tenant_models.py), [test_ragflow_live_preflight.py](test_ragflow_live_preflight.py), [test_ragflow_qa_support.py](test_ragflow_qa_support.py) | Our changes to the vendored RAGFlow, and the RAGFlow helper scripts |
| [test_docs_cli_examples.py](test_docs_cli_examples.py) | Every documented `am` command parses and every tool name in the docs is a registry name |
| [test_surface_parity.py](test_surface_parity.py), [test_docs_truth.py](test_docs_truth.py), [test_readme_parity.py](test_readme_parity.py), [test_readme_quickstart.py](test_readme_quickstart.py) | Docs that must match the code: the HTTP and CLI surfaces, the gateway policy, and the English and Chinese READMEs |
| [test_repository_layout.py](test_repository_layout.py) | Folder hygiene and the 500-line product-file guard |
| [test_repo_hygiene.py](test_repo_hygiene.py), [test_gate_local.py](test_gate_local.py), [test_feature_inventory.py](test_feature_inventory.py), [test_memory_skill_selftest.py](test_memory_skill_selftest.py), [test_memory_skill_selftest_cleanup.py](test_memory_skill_selftest_cleanup.py) | Repository and gate tooling |
| [acceptance/](acceptance/) | Hermetic tests of the live acceptance suite kit (`scripts/acceptance/`) and the guard that keeps the retired live gates out of the tree |
| [extensions/](extensions/README.md) | Tests of the RAGFlow client, including live ones |
| [security/](security/README.md) | Tests of the secret scanner |
| [ui/](ui/) | Browser tests of the Workbench and the RAGFlow viewers with Playwright; they run only with `AM_UI_E2E=1` and a live gateway |
| [test_workbench_keyboard_walk.py](test_workbench_keyboard_walk.py) | The keyboard walk of the static Workbench in Chromium against a mocked API ([_support/_workbench_walk_support.py](_support/_workbench_walk_support.py)); marked `browser`, run by the gate's `js` step, never skipped |
| [_support/](_support/) | Import-path helpers shared by tests, on the pytest `pythonpath`. [agents_memory_policy.py](_support/agents_memory_policy.py) is the repo-wide test policy (DB isolation, the DB-skip count, `free_port`), loaded for every test path by `addopts` in `pyproject.toml`. The `_*_support.py` and `_ragflow_test_fake.py` modules there are the fixtures the colocated package tests share; they live here so the wheel never ships them |
| [conftest.py](conftest.py), `_*_support.py` | Shared fixtures for the gateway and the split test suites |

## Database-backed tests

Pytest never inherits writable memory database credentials from `secrets.env`.
Database-backed tests skip unless `AGENTS_MEMORY_TEST_QA_DSN` explicitly names a
loopback PostgreSQL database whose name contains `qa` or `test`.

When it is set, the root pytest policy binds `AGENTS_MEMORY_DSN` to that QA target. If
migrations are configured, the migration DSN must use the same loopback host, port, and
database.

Do not point this variable at the normal server or a production/shared database. The local
release gate, [`scripts/gate_local.sh`](../scripts/gate_local.sh), starts a throwaway
`agents_memory_qa` Postgres and sets it for you, unless you already exported
`AGENTS_MEMORY_TEST_QA_DSN`. To run only the memory gates, follow
[`run_memory_gates.sh`](../scripts/ci/run_memory_gates.sh) with a disposable database.
