# memory

Agent memory and the Postgres store behind it. This package holds the MCP server that AI
agents connect to, the `am` command-line tool, the database schema and migrations, the
RAGFlow client, and the Workbench web app.

A few terms used below:

- A *workspace* is a personal or team space. Its data is kept apart from every other
  workspace by its *tenant* id.
- An *investigation* is an agent's working record: findings, ruled-out ideas and the
  sources behind each claim. It is stored as an append-only list of events.
- A *verb* is one operation, such as `remember` or `recall`. `verbs.py` lists every verb
  once, and the MCP tools, HTTP API, `am` CLI and Claude Code skill are all built from it.

`python -m agents_memory.memory` runs the `am` CLI; `am mcp serve` starts the stdio MCP server.

## What is inside

| Files | What they do |
| --- | --- |
| [verbs.py](verbs.py) | The verb registry: one row per operation, shared by every surface |
| [server.py](server.py), [server_auth.py](server_auth.py), `server_tools_*.py` | The MCP server: key checks, workspace scoping, and the tools grouped by area (investigations, memory, documents, annotations, workspaces) |
| [cli/](cli/) | The `am` command-line tool. API mode talks to the platform over HTTP; `--profile local` runs in process against `AGENTS_MEMORY_DSN`. |
| [__main__.py](__main__.py) | Entry point for `python -m agents_memory.memory` |
| [web_api.py](web_api.py) / [web/](web/) | Browser workbench and bearer-key HTTP transport over the existing guarded/scoped MCP operations; no operator-alias access |
| [repo.py](repo.py), `repo_*.py` | The memory store over SQLAlchemy: transactions, the event log, investigation and memory verbs, reads and redaction |
| [recall.py](recall.py), [recall_select.py](recall_select.py), [recall_match.py](recall_match.py), [recall_llm.py](recall_llm.py) | Recall: pick the most relevant records within a size budget, then summarize them, with an optional model and a plain fallback |
| [db.py](db.py), [_dsn.py](_dsn.py) | Database engine setup, and reading the connection strings from the environment or `secrets.env` |
| [migrate.py](migrate.py), [migrations/](migrations/README.md), [provision.py](provision.py) | Schema setup: create the database and roles once, then apply the ordered SQL migrations |
| [rls.py](rls.py) | Row-level security support: sets the workspace context for each transaction and lists the exempt tables |
| [scopes.py](scopes.py) | Builds the workspace scope for an authenticated key |
| [keymint.py](keymint.py), [keyring.py](keyring.py) | Creating access keys (the only code that inserts into `api_keys`), and the named key list a hosted MCP server can serve |
| [accounts.py](accounts.py), [auth_links.py](auth_links.py), [mail.py](mail.py), [mail_templates/](mail_templates/) | Native accounts and passwords, one-time links (invite, reset, magic sign-in), and the email that delivers them |
| [teams.py](teams.py), [team_invites.py](team_invites.py), [team_lifecycle.py](team_lifecycle.py) | Teams, members, invitations, leaving a team, ownership transfer and archiving |
| [retention.py](retention.py), [retention_policy.py](retention_policy.py), [retention_documents.py](retention_documents.py), [retention_job.py](retention_job.py) | Per-team retention policies and the job that deletes expired data |
| [annotations.py](annotations.py), [prompt_templates.py](prompt_templates.py) | Document annotations and reusable prompt templates |
| [ragflow_index.py](ragflow_index.py), [ragflow_memory_ops.py](ragflow_memory_ops.py), [ragflow_documents.py](ragflow_documents.py), [ragflow_datasets.py](ragflow_datasets.py), [ragflow_noop.py](ragflow_noop.py) | The RAGFlow client used for documents and search. When `RAGFLOW_API_KEY` is unset, a no-op client is used instead. |
| [ragflow_tenants.py](ragflow_tenants.py), [ragflow_tenants_cli.py](ragflow_tenants_cli.py), [ragflow_admin.py](ragflow_admin.py), [ragflow_models.py](ragflow_models.py), [token_vault.py](token_vault.py) | One private RAGFlow tenant per workspace: creating it, applying the operator's models, and sealing its token at rest |
| [ragflow_migrate.py](ragflow_migrate.py), [ragflow_migrate_base.py](ragflow_migrate_base.py), [ragflow_migrate_chats.py](ragflow_migrate_chats.py), [move_projections.py](move_projections.py) | One-time moves of older data into each workspace's own tenant and datasets |
| [scope_datasets.py](scope_datasets.py), [workspace_datasets.py](workspace_datasets.py) | Which RAGFlow datasets belong to a workspace, and named datasets an owner can create, rename and delete |
| [errors.py](errors.py), [error_catalog.py](error_catalog.py), [envelope.py](envelope.py), [idempotency.py](idempotency.py) | The one error catalog (codes, HTTP statuses, CLI exit codes, English and Chinese text), and the `Idempotency-Key` replay check |
| [__init__.py](__init__.py) | Package marker and overview |
| `test_*.py`, [conftest.py](conftest.py) | The unit tests; their shared helpers live in [tests/_support/](../../tests/_support/), outside the wheel |

## Running the tests

A plain `pytest` from the repository root includes this folder. To run only these tests:

```bash
pytest agents_memory/memory              # unit suite; database tests skip without a QA database
bash scripts/ci/run_memory_gates.sh   # the full gates against a throwaway Postgres
```

Database-backed tests need a test database; see
[Database-backed tests](../../tests/README.md#database-backed-tests).
