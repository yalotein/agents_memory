# Agent memory without RAGFlow

This guide sets up only the memory part of agents-memory: a place where your AI agent
records what it found, what it ruled out and where its evidence came from. It needs Python
and a Postgres database, and nothing else. There is no RAGFlow and no Docker.

Use it when one person wants their agent to keep investigation notes. If you want a team
to share documents, follow the [Get started](../../README.md#get-started) steps in the
README instead.

Two terms used below:

- An **access key** is a secret that starts with `sk_am_`. Your agent and the `am` command
  line use it to prove who they are.
- **MCP** (Model Context Protocol) is the standard way AI assistants such as Claude Code or
  Cursor connect to outside tools. agents-memory runs as an MCP server.

## 1. Install and create your settings file

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
pip install -e ".[dev]"
./scripts/gen_secrets.sh    # creates secrets.env, which git ignores
```

All settings live in `secrets.env`. The [secrets guide](secrets.md) explains each one.

## 2. Prepare the database

agents-memory keeps its data in its own database, schema and roles. One script creates
them on any Postgres 15 or newer: plain Postgres, [Pigsty](https://pigsty.cc), or a
managed service.

```bash
AM_PG_OWNER_DSN=<owner connection string> AM_APP_PASSWORD=<app password> \
    AM_MIGRATE_PASSWORD=<migrate password> python scripts/provision_postgres.py
python -m agents_memory.memory.migrate
```

- The owner connection string must belong to a role that can create databases and roles,
  for example a superuser, Pigsty's `dbuser_dba`, or a managed provider's `postgres` user.
- The script creates the `agents_memory` database and schema, plus two roles: `am_migrate`,
  which changes tables, and `am_app`, which the application runs as. It is safe to run
  again. Existing passwords change only if you pass `--reset-passwords`.
- `migrate` then creates the tables.

Put the matching connection strings in `secrets.env` (`AGENTS_MEMORY_DSN` for `am_app`,
`AGENTS_MEMORY_MIGRATE_DSN` for `am_migrate`). The [accounts guide](accounts.md#provision-the-database)
shows what the script prints.

## 3. Create your access key

Nothing creates a key for you. Make one directly against the database:

```bash
set -a; . secrets.env; set +a
am --profile local --as you keys create
```

The first line loads `secrets.env` into your shell. The second creates a key for the user
named after `--as` (here `you`); `--profile local` means "talk to the database directly".
The key starts with `sk_am_` and is shown once, so save it in `secrets.env` as
`AGENTS_MEMORY_API_KEY`. The database keeps a hash of it, never the key itself (beside the
hash it keeps the key's first characters and last four, so a page can show which key it is).

## 4. Connect your AI assistant

Add agents-memory as an MCP server in your assistant's settings. This example loads the
settings file at start-up, so no key is written into the config:

```jsonc
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m agents_memory.memory mcp serve"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

Your assistant now has tools to start an investigation, record findings and ruled-out
ideas, and recall them in a later session.

## 5. Or use the command line

The `am` command works directly against the database when you pass `--profile local`:

```bash
am --profile local --as you investigations list
am --profile local --as you investigations recall <investigation-id>
am --help       # every command
```

The first command lists your investigations with their ids. The second gives a short summary of
one investigation: what still needs attention, what was decided, what is still open, and
the sources behind the conclusions.

Without `--profile local`, `am` talks to the agents-memory API instead. Start it with
`python -m agents_memory.platform` (it listens on port `8009`), or point
`AGENTS_MEMORY_ORCHESTRATOR_URL` at a running deployment. Some commands, such as the
saved prompt commands under `am prompts`, need the API.

The same API serves the Workbench at `http://127.0.0.1:8009/workbench`. Sign in with your
access key to browse memories, list keys and revoke them. Creating or rotating a key needs an
email sign-in plus the account password (see
[Access keys and passwords](accounts.md#access-keys-and-passwords)). Without `RAGFLOW_API_KEY` it hides Annotations,
Open and Datasets, and `GET /ready` answers `"mode": "memory_only"`.

## Next steps

- The [analyst guide](../RUNBOOK_ANALYST_DOGFOOD.md) walks through one real investigation
  and the checks that show the memory was kept.
- [CLI profiles and credentials](cli-profiles.md) explains CLI profiles and which
  key the CLI uses.
