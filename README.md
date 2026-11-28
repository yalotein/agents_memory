<div align="center">

<img src="ragflow/web/public/logo.svg" alt="agents-memory" width="160"/>

# agents-memory

**A shared, self-hosted knowledge base and memory for teams and their AI agents.**

[![License: MPL-2.0](https://img.shields.io/badge/License-MPL--2.0-blue.svg)](LICENSE)
[![Engine: RAGFlow v0.27.2](https://img.shields.io/badge/Engine-RAGFlow%20v0.27.2-1a73e8)](https://github.com/infiniflow/ragflow)

[中文说明](docs/README_zh.md)

</div>

## What is agents-memory?

agents-memory turns [RAGFlow](https://github.com/infiniflow/ragflow), an open-source
document search and chat engine, into a place where a team works together. Your team
uploads documents once, and everyone on the team can search them, chat with them and
annotate them. Your AI agents, such as Claude Code or Cursor, get the same documents plus a
memory that lasts between sessions: what they found, what they ruled out, and the evidence
behind each conclusion.

Everything runs on your own machines. Your documents and memories stay in your own
Postgres database and your own RAGFlow.

## What you can do with it

- **Work in shared team spaces.** Each person has a personal workspace, and each team has
  its own. Invite people by email; they see the team's documents and nothing else.
- **Search and chat over your documents.** Upload PDFs, Word files, slides or web pages.
  RAGFlow parses them, and every chat answer links back to the passage it came from.
- **Annotate documents.** Highlight a passage in the document viewer and leave a note for
  yourself or for the whole team.
- **Give your AI agents a memory.** Agents record findings, ruled-out ideas and the sources
  behind their conclusions, and pick up where they left off in the next session.
- **Use it the way you prefer.** The same features are available in the browser, through
  MCP for AI assistants, from the `am` command-line tool, and over an HTTP API.

## How it fits together

```mermaid
flowchart LR
    people["People<br/>(web browser)"] --> wb["Workbench<br/>sign-in, workspaces, teams"]
    wb --> rf["RAGFlow<br/>documents, search, chat"]
    agents["AI agents<br/>(MCP, am CLI, HTTP API)"] --> api["agents-memory API"]
    wb --> api
    api --> pg[("Postgres<br/>accounts, teams, memories")]
    api --> rf
```

- **The Workbench** is the web app people sign in to. You pick a workspace there, and it
  opens RAGFlow's pages for that workspace only.
- **RAGFlow** stores and searches the documents. Each workspace gets its own private
  space inside RAGFlow (called a *tenant*), so one team can never see another team's files.
- **The agents-memory API** handles accounts, teams, access keys and agent memory. It
  keeps that data in Postgres.

Read more in the [architecture overview](docs/architecture/overview.md).

## Get started

These steps set up agents-memory for a team on one machine, using Docker. If you only want
memory for your own AI agent, without shared documents, see
[Agent memory without RAGFlow](docs/usage/agent-memory-only.md) instead.

**You need:**

- Docker with Docker Compose 2.20 or newer
- Python 3.13
- An API key for an embedding model, which RAGFlow uses to index documents. The guides
  use [DashScope](docs/usage/keys/dashscope/README.md).
- An API key for a chat model, which RAGFlow uses to answer questions. The guides use
  [OpenRouter](docs/usage/keys/openrouter/README.md).

The first start takes a while, because Docker downloads several images.

### 1. Get the code and create your settings file

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
./scripts/gen_secrets.sh                  # creates secrets.env with generated passwords
python scripts/platform_deploy.py init    # adds the database passwords
```

All settings and passwords live in one file, `secrets.env`, which git ignores. The
commands never print the values. The [secrets guide](docs/usage/secrets.md) explains each setting.

### 2. Start RAGFlow

```bash
python scripts/platform_deploy.py ragflow-env   # writes RAGFlow's own settings file
docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d
```

Next, tell agents-memory how to use RAGFlow. Open `secrets.env` and fill in:

- **The RAGFlow service key** (`RAGFLOW_API_KEY`) and the address where the platform can
  reach RAGFlow.
- **A RAGFlow admin account for agents-memory** (`RAGFLOW_PROVISIONER_EMAIL` and
  `RAGFLOW_PROVISIONER_PASSWORD`). agents-memory uses it to create a private space in
  RAGFlow for each workspace. You create this account once with RAGFlow's admin tool.
- **Your model keys**: the embedding key, and the chat key with its model name.

The [RAGFlow setup guide](docs/usage/platform-deployment.md#self-hosted-ragflow-in-docker)
explains where each value comes from. It also shows how to create the admin account, and
how to create the service key without an email server.

### 3. Start agents-memory and create the first account

```bash
python scripts/platform_deploy.py check     # checks your settings; fix anything it reports
python scripts/platform_deploy.py up        # starts the API, the database and the Workbench
python scripts/platform_deploy.py create-user --email you@example.com
```

`create-user` prints a one-time link. Open it, choose a password, and sign in at
<http://127.0.0.1:18081/workbench>.

### 4. Create a team and add documents

1. In the Workbench, click **Create team**.
2. On the new team's **Members** tab, add teammates by email. If you have not set up email, run
   `create-user` for each teammate first, and send them the link it prints.
3. Open the team workspace. Upload a document, start parsing it, and when parsing
   finishes, ask about it in **Chats**.

Your teammates now see the same documents when they open the team.

### 5. Connect your AI assistant (optional)

In the Workbench, open **Access keys** and create a key. Put it in the
`AGENTS_MEMORY_API_KEY` environment variable of the shell you start your assistant from.
Then add agents-memory to your assistant. For Claude Code:

```bash
claude mcp add --transport http agents-memory http://127.0.0.1:18080/am/v1/mcp/ \
  --header 'Authorization: Bearer ${AGENTS_MEMORY_API_KEY}'
```

Keep the single quotes: Claude Code saves `${AGENTS_MEMORY_API_KEY}` as written and reads the
variable when it connects, so the key never lands in its config file.

Your assistant can now search the workspace's documents and keep investigation notes.
The [analyst guide](docs/RUNBOOK_ANALYST_DOGFOOD.md) shows a full working session.

## Where to go next

| I want to... | Read |
| --- | --- |
| Learn the Workbench: workspaces, teams, datasets, annotations | [Workspaces and annotations](docs/usage/workspaces-and-annotations.md) |
| Invite people, reset passwords, set up email | [Accounts](docs/usage/accounts.md) and the [Resend key guide](docs/usage/keys/resend/README.md) |
| Deploy for a team, put it behind a private network, back it up | [Deployment](docs/usage/platform-deployment.md) |
| Run it day to day: retention, upgrades, key rotation | [Operations](docs/usage/operations.md) |
| Use agent memory from MCP or the `am` command line | [Agent memory without RAGFlow](docs/usage/agent-memory-only.md) and the [analyst guide](docs/RUNBOOK_ANALYST_DOGFOOD.md) |
| Upload and search documents from an agent | [Document tools for agents](docs/usage/corpus-file-ingest.md) |
| Upgrade from an earlier version | [Upgrading to 0.3](docs/usage/upgrading-to-0.3.md) |
| See what is finished and what is still partial | [Component status](docs/architecture/component-status.md) |
| Understand the design | [Architecture](docs/architecture/README.md) |
| Develop, run the tests, or try the multi-agent demo | [Contributing](docs/CONTRIBUTING.md) and [Testing and development](docs/architecture/testing-and-development.md) |

The full list of docs is in the [documentation index](docs/index.md).

## Project status

agents-memory 0.3.1 is the current release. The team workspace, document sharing,
annotations and agent memory work end to end and are covered by a live acceptance suite.
Some parts are still partial, such as the optional built-in assistant. The
[component status page](docs/architecture/component-status.md) lists what is finished
and what is not.

## License

agents-memory is licensed under [MPL-2.0](LICENSE). The bundled RAGFlow engine keeps its
own license; see [NOTICE](NOTICE).
