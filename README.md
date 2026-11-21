<div align="center">

<img src="ragflow/web/public/logo.svg" alt="agents_memory" width="180"/>

# agents_memory

**The agent that remembers. Self-hosted RAG + memory for your team.**

[![License: MPL-2.0](https://img.shields.io/badge/License-MPL--2.0-blue.svg)](LICENSE)
[![Self-hosted](https://img.shields.io/badge/Deployment-Self--hosted-4c1)](docs/architecture/overview.md)
[![Powered by RAGFlow](https://img.shields.io/badge/Engine-RAGFlow%20v0.27.2-1a73e8)](https://github.com/infiniflow/ragflow)

[Quick Start](#-quick-start) · [Features](#-features) · [How It Works](#-how-it-works) · [Docs](docs/architecture/README.md) · [Issues](https://github.com/yalotein/agents_memory/issues)

[中文文档](README_zh.md)

> ℹ️ The manually recorded [workspace walkthrough](docs/assets/demo-video/README.md)
> demonstrates agents-memory sign-in and workspace selection, shared team documents,
> upload and parsing, retrieval, cited chat, Search, and native RAGFlow Agent retrieval.
> It also shows a separate investigation-memory MCP/CLI example. See the
> [`demo runbook`](docs/usage/demo-media-runbook.md) and [implementation status](docs/architecture/component-status.md).

</div>

---

## 🤔 What is agents_memory?

**agents_memory** is an out-of-the-box **self-hosted RAG + agent-memory platform**.
Knowledge-base retrieval, document parsing, chat assistants, and agent workflows all
come from the built-in RAGFlow engine — and on top of that, it fills the piece most
RAG products are missing: **durable memory and defensible conclusions**.

In one sentence:

> Ordinary RAG reads and forgets. agents_memory **remembers every investigation** —
> what you looked up, what you ruled out, and where the evidence for each conclusion
> lives — across sessions.

Think of it as:

- 🗂️ **A team knowledge base** — drop in PDFs / Word / PPT / web pages, parsed into searchable knowledge in seconds
- 💬 **Chat assistants with memory** — every answer carries citations you can click and verify
- 🕵️ **Investigations** — record findings, ruled-out directions, and the basis for conclusions through MCP, the `am` CLI or the Skill; pick the thread up next session
- 🔌 **An MCP server** — call memory and retrieval tools straight from Claude Code / Cursor
- 🕸️ **A multi-agent foundation** — the A2A protocol lets agents collaborate, with tenancy and permission isolation built in

Demo screenshots and videos are captured manually — the runbook:
[`docs/usage/demo-media-runbook.md`](docs/usage/demo-media-runbook.md).
Watch the [English walkthrough](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.en.mp4) or
[Chinese walkthrough](https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/agents-memory-workspace.zh.mp4); captions,
screenshots, and exact coverage notes are in the
[demo index](docs/assets/demo-video/README.md). The walkthrough covers team entry and
sharing, document upload, retrieval, cited chat, Search Apps, a configured Agent retrieval
workflow, and a separate MCP investigation-memory example.

## ✨ Why agents_memory?

Agent-memory products each have their strengths, but most of them solve **conversational
memory** (user preferences, facts, chat history). agents_memory solves something else:
**investigation-grade working memory** — what was checked, what was ruled out, and where
the evidence behind each conclusion lives, persisted as first-class objects, bundled
out of the box with a full RAG engine ([RAGFlow](https://github.com/infiniflow/ragflow)).

| Feature | [Mem0](https://github.com/mem0ai/mem0) | [Zep](https://github.com/getzep/graphiti) | [Letta](https://github.com/letta-ai/letta) | [LangMem](https://github.com/langchain-ai/langmem) | **agents_memory** |
|---|:---:|:---:|:---:|:---:|:---:|
| Conversational memory / user preferences | ✅ | ✅ | ✅ | ✅ | ✅ |
| Investigation-grade memory (findings / ruled-out / conclusions) | ❌ | 🟡 temporal graph approximates | ❌ | ❌ | ✅ native memory verbs |
| Claim provenance (replayable audit chain) | ❌ | 🟡 partial | ❌ | ❌ | ✅ `get_provenance` |
| Compressed recall (what matters / decided / still open) | ❌ | 🟡 | ❌ | ❌ | ✅ `recall_investigation` |
| Built-in knowledge base (parsing / chunking / retrieval / chat UI) | ❌ bring your own | ❌ bring your own | 🟡 basic | ❌ bring your own | ✅ RAGFlow v0.27.2 |
| Agent workflow canvas (48 operators / templates) | ❌ | ❌ | ✅ | 🟡 LangGraph | ✅ bundled RAGFlow |
| Ready-to-use web UI | ❌ | 🟡 paid cloud | ✅ | ❌ | ✅ |
| Multi-tenancy + API-key isolation | ✅ cloud | ✅ | 🟡 | ❌ | 🟡 per-workspace memory scopes; one RAGFlow tenant per workspace behind the gateway |
| Event-sourced audit log | ❌ | 🟡 | ❌ | ❌ | ✅ |
| Deployment | OSS + cloud | OSS (Graphiti) + cloud | OSS + cloud | SDK | ✅ fully self-hosted |

> 🟡 = partial / requires extra work. Mem0, Zep, Letta and LangMem are all excellent
> memory-layer products. The positioning difference: **they give agents memory of
> conversations; agents_memory gives analysts memory of investigations** — bundled
> with a full RAG engine and UI, ready to run.

## 🎁 Features

### 1. Knowledge bases (Datasets)
- **15 chunking templates**: General, Q&A, Resume, Manual, Table, Paper, Book, Laws, Presentation, Picture, One, Audio, Email, Tag, Knowledge Graph
- Deep document understanding (DeepDoc): layout analysis, OCR, table structure recognition
- **Retrieval testing page**: test recall right after upload — no more blind tuning
- **Knowledge graph**: automatic entity-relation extraction with visual browsing
- File manager: folders, bulk upload, in-browser document preview

### 2. Chat assistants (Chats)
- Knowledge-base-grounded chat — **every answer carries citation blocks** that link to the source
- Tunable temperature, top_p, context window, opening greetings
- One-click **embed code** to put an assistant on any website (widget / iframe / API)
- Shareable conversation links

### 3. Agent workflows (Agent Canvas)
- Visual canvas: drag nodes, wire them up, run the workflow
- **48+ built-in operators**: retrieval, categorization, rewrite, iteration, code execution, SQL, email, crawler…
- Built-in search tools: Wikipedia, ArXiv, PubMed, Google Scholar, Tavily, SearXNG…
- Agent template gallery: start from ready-made templates
- Run logs and a debugging panel

### 4. Search apps
- Standalone search-engine-style UI scoped to chosen knowledge bases
- Mind-map style result organization, highlighted document preview
- Shareable and embeddable too

### 5. Agent memory ⭐ the differentiator
- **Investigation-grade memory verbs**: `start_investigation` → `record_finding` / `record_ruled_out` / `record_claim_provenance` → `recall_investigation`
- **Compressed recall**: returns "what matters now / decided / still open / why" — not a raw transcript
- **Defensible conclusions**: `get_provenance` returns the full evidence chain behind a conclusion
- Ruled-out tracking: `list_ruled_out` prevents re-treading dead ends

### 6. MCP server
- Use the memory tools directly in MCP-capable clients like **Claude Code / Cursor**
- API-key authentication (`sk_am_` prefix, only hashes stored)

### 7. Platform
- **Multi-tenancy + team collaboration**: member management, scoped permissions
- **Workspace entry**: choose an accessible personal or team workspace; team members share its dataset files, while chat history is account-private
- **Model management**: OpenAI-compatible endpoints and vendor factories, organized by chat / embedding / rerank / TTS
- **Prompt template management**: personal/team-scoped templates are available through the authenticated `/am/v1/tools` RPC, `am prompts`, MCP, and the Memory Skill. Templates need model-backed agent mode (`AGENTS_MEMORY_AGENT_MODE=llm`): pass `prompt_template_id` to `POST /am/v1/agent/messages` to apply one to a turn. That route is an API for agents; people chat with their documents in RAGFlow Chats.
- **RAGFlow Admin console**: engine-level service and user management; enterprise extensions vary by deployment
- **HTTP API + Python SDK**: agents-memory memory operations use its API/MCP/Skill surfaces; the vendored engine also provides the [RAGFlow Python SDK](ragflow/sdk/python/README.md)

These workflow, Search, and chat capabilities are provided by the bundled RAGFlow engine.
The workspace gateway connects agents-memory sign-in and workspace selection to the native
RAGFlow UI. Dataset operations are scoped to the selected workspace, team dataset files are
shared, and chats are private to the signed-in agents-memory account. The gateway uses the
configured RAGFlow service identity for native RAGFlow operations.

## 🚀 Quick start

This snapshot is a **partial checkout**: some components are design-only. The quick
start is therefore four honest tiers — three runnable today, one clearly marked
as not release-accepted. Read [`docs/architecture/component-status.md`](docs/architecture/component-status.md)
for the full real-vs-design matrix.

### Prerequisites

- **Tier a:** Docker ≥ 24 (with compose), Docker Compose ≥ v2.26, Python 3.13
- **Tier b:** Python 3.13 and **Postgres 13+** (plain, [Pigsty](https://pigsty.cc), or a
  managed Postgres used as plain Postgres all work)
- **Tier c:** everything above, plus the partial LangGraph RAG agent; requires configured
  RAGFlow and model credentials, and is not release-accepted yet (see component-status.md)
- **Tier d:** Docker Compose ≥ 2.20 and Python 3.13 (no host Node.js), plus a running
  RAGFlow

### (a) A2A demo fleet — fully runnable

Three demo agents + infra in Docker, driven end-to-end over HTTP:

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
pip install -e .[dev]                                 # test dependencies
./scripts/gen_secrets.sh                              # git-ignored secrets.env with the fleet keys
docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build
source scripts/secrets.sh                             # exports the A2A keys the suite sends
python tests/test_real_a2a.py                         # end-to-end A2A suite
docker compose --env-file secrets.env -f docker-compose.test.yml down   # teardown
```

### (b) Memory + provenance wedge — fully runnable ⭐

The flagship working path: investigation-grade memory verbs over Postgres, served as
an MCP server (Claude Code / Cursor) or the `am` CLI.

```bash
pip install -e .[dev]
./scripts/gen_secrets.sh        # creates git-ignored secrets.env — edit it
                                # (DSN and passwords; see SECRETS.md)

# Database + role + schema provisioning on any Postgres 13+ (idempotent). The owner
# DSN needs CREATEDB and CREATEROLE (a superuser, Pigsty's dbuser_dba, a managed
# provider's postgres). Creates the agents_memory database and schema with the am_migrate (DDL)
# and am_app (runtime DML) roles; existing role passwords change only with --reset-passwords.
AM_PG_OWNER_DSN=<owner dsn> AM_APP_PASSWORD=<app password> \
    AM_MIGRATE_PASSWORD=<migrate password> python scripts/provision_postgres.py

python -m extensions.memory.migrate   # apply the migrations (tables) as am_migrate
set -a; . secrets.env; set +a   # export AGENTS_MEMORY_DSN
am --profile local --as you keys create   # mints your sk_am_ key (plaintext shown once)
```

Provisioning is `scripts/provision_postgres.py` (`python -m extensions.memory.provision`;
the gates and compose run the same module). `migrate` only creates **tables** — the
database, roles, schema, and default privileges come from the provisioning step.

Nothing seeds a key for you — `am --profile local --as <name> keys create` is the
bootstrap: it mints a key directly over `AGENTS_MEMORY_DSN` (Postgres-native; no
orchestrator; only the key's hash is stored). Export the plaintext as
`AGENTS_MEMORY_API_KEY` (or pipe it to `--api-key-stdin`) and it authenticates the CLI and the
MCP server alike. `am auth login` is a different, optional path: it signs in to the
orchestrator at :8009 (tier c) with an email/password account and provisions a key
over HTTP — not part of this Postgres-only bootstrap.

Then either wire the MCP server into your AI client:

```jsonc
// mcpServers config — secrets injected via secrets.env, never inlined in JSON
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m extensions.memory mcp serve"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

or use the CLI. Its default profile calls the platform API, so start the platform first with
`python -m extensions.platform` (it serves `:8009`; `AGENTS_MEMORY_ORCHESTRATOR_URL` points the
CLI elsewhere). Then `am investigations list` / `am investigations recall <id>` are
authenticated by the key you minted above; `am --help` lists the whole noun-verb command tree.
Without the platform, `am --profile local --as you investigations list` runs the same tools
directly over `AGENTS_MEMORY_DSN`.
For reusable prompts (platform running), use `am prompts list`,
`am prompts create "Research" --prompt "Cite every factual claim."`,
`am prompts update <template-id> --name ... --prompt ...`, and
`am prompts delete <template-id>`. API clients can pass a saved template's
`prompt_template_id` to model-backed `POST /am/v1/agent/messages`.
Full analyst walkthrough:
[`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md).

### (c) Single-agent RAG path — partial implementation, not release-accepted

The `:8009` `POST /am/v1/agent/messages` endpoint has two paths. Its default mode recalls and
persists thread-scoped memory with a deterministic response. Optional
`AGENTS_MEMORY_AGENT_MODE=llm` now retrieves passages from the workspace's RAGFlow
datasets (the workspace's own RAGFlow tenant), asks the configured OpenAI-compatible model
to answer from memory and corpus evidence, validates `[M#]`/`[C#]` citations, and returns
source identifiers. The model can also request additional read-only retrieval through the
same workspace index; it needs no RAGFlow MCP server. The platform pins every request to
the selected workspace and caps results; it does not expose dataset listing
or mutation tools to the model. Hermetic regressions cover the tool loop and
cross-dataset rejection. The native RAGFlow Agent workflow is available in the
workspace UI and demonstrated in the walkthrough. The agents-memory agent
endpoint is a separate, optional orchestration path.

`scripts/start_all.sh` warns when RAGFlow (:9380) is not running, then starts the :8009
platform app (`python -m extensions.platform`); it does not start RAGFlow itself. `bash scripts/stop_all.sh` stops the app
process. The Workbench workspace gateway opens the native RAGFlow UI after
authorized workspace selection. The walkthrough demonstrates shared documents,
retrieval, cited chat, Search, and native Agent retrieval. Implementation overview:
[`docs/architecture/component-status.md`](docs/architecture/component-status.md).

### (d) Team workspace in the browser

The platform stack (API, Postgres and the Workbench gateway) in Docker Compose, with a
team that shares documents in RAGFlow. The image builds the UI, so the host needs no
Node.js toolchain. Details: [First owner and team](docs/usage/platform-deployment.md#first-owner-and-team).

#### First owner and team

```bash
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory
./scripts/gen_secrets.sh                      # git-ignored secrets.env from the template
python scripts/platform_deploy.py init        # platform passwords (values never printed)
```

Edit `secrets.env`: set `RAGFLOW_API_KEY`, the RAGFlow network values and the
`RAGFLOW_PROVISIONER_EMAIL`/`RAGFLOW_PROVISIONER_PASSWORD` superuser that creates one RAGFlow
tenant per workspace on the admin server `:9381` (create it once:
[RAGFlow provisioner](docs/usage/operations.md#ragflow-provisioner)). RAGFlow Chats need a chat
model: set `AM_AGENT_API_KEY` (your OpenRouter key) and `OPENROUTER_CHAT_MODEL`, and every
workspace tenant gets them as its chat default. For a RAGFlow in
Docker see [Self-hosted RAGFlow in Docker](docs/usage/platform-deployment.md#self-hosted-ragflow-in-docker);
to register its service user and mint the key without SMTP see the
[RAGFlow tenant bootstrap](docs/usage/ragflow-live-tests.md#one-time-tenant-bootstrap-ragflow-rest-only-no-restarts).

```bash
python scripts/platform_deploy.py check       # preflight; fix every error line
python scripts/platform_deploy.py up
python scripts/platform_deploy.py create-user --email owner@example.com
```

1. `create-user` prints a one-time set-password link. Open it, set a password, and sign in
   at `http://127.0.0.1:18081/workbench`.
2. Click "Create team".
3. Open "Manage team" and add `bob@example.com` by email; Bob gets an invite mail. With
   `MAIL_BACKEND=none`, run `python scripts/platform_deploy.py create-user --email bob@example.com`
   before adding him: it prints his link, and the add then finds his account.
4. "Open" the team workspace, upload and parse a document in its RAGFlow dataset, and ask
   about it in RAGFlow Chats. Bob sees the same workspace card and documents.

## 🧠 How it works

```mermaid
flowchart TB
    subgraph client["Your entry points"]
        UI["Browser UI (workspace entry)"]
        CC["Claude Code / Cursor<br/>(MCP)"]
    end
    subgraph platform["agents_memory"]
        ORCH["LangChain orchestrator (8009)<br/>owns memory · auth · audit"]
        MEM["Memory wedge MCP (stdio)<br/>start_investigation / record_finding / recall"]
        GW["Workspace gateway<br/>identity · membership · dataset scope"]
        RF["RAGFlow engine (9380) + RAGFlow MCP (9382)<br/>parse · retrieve · chat · agent"]
        A2A["A2A protocol<br/>agent ↔ agent"]
    end
    DB[("Postgres (plain or Pigsty)<br/>memory · accounts · tenancy · audit")]

    UI --> GW --> RF
    CC --> MEM
    ORCH --> RF
    ORCH --> DB
    MEM --> DB
    RF --> A2A
```

**Memory ≠ Artifact**: agent memory (sessions, facts, conclusions, audit) belongs to
the orchestrator and lives in Postgres; business artifacts (parsed documents,
chunks, vectors) belong to the RAGFlow engine. The two layers stay decoupled and scale
independently. Full architecture in
[`docs/architecture/overview.md`](docs/architecture/overview.md).

## 🧪 Tests

The default `pytest` selection comes from `testpaths` in `pyproject.toml` —
`tests/`, `extensions/testing/`, `extensions/platform/`
(`ragflow/` excluded). The memory wedge is **not** in `testpaths`; run it explicitly.
Pass counts in dated changelogs are historical snapshots, not results for the current checkout.

```bash
pip install -e .[dev]
ruff check .
pytest                       # default testpaths selection (unit + gate tests)
pytest extensions/memory     # memory-wedge suite — NOT in the default selection
bash scripts/ci/run_memory_gates.sh  # hard gates (isolation/idempotency/DSN-down)
                                     # against a throwaway Postgres, CI-identical
docker compose -f docker-compose.test.yml up -d --build # A2A multi-agent test fleet
python tests/test_real_a2a.py                           # end-to-end A2A suite
```

## 🗺️ Roadmap

- [ ] Stronger hybrid recall (vector + structured) for memory
- [ ] Simplify agents-memory sign-in and workspace entry, with a persistent account session that carries into RAGFlow without manual key handling; keep API-key authentication for CLI and MCP
- [ ] Admin monitoring dashboards (enterprise extension)
- [ ] One-command full-stack Docker orchestration

## 🌍 Community & support

- 📖 Architecture & component status: [`docs/architecture/`](docs/architecture/README.md)
- 🧭 Analyst walkthrough: [`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md)
- 🔐 Secrets management: [`SECRETS.md`](SECRETS.md)
- 📁 Repository map: docs index [`docs/README.md`](docs/README.md) · [`extensions/`](extensions/README.md) · [`config/`](config/README.md) · [`tests/`](tests/README.md) · CI [`.github/`](.github/README.md)
- 🐛 Issues: open a GitHub issue

PRs welcome! See [`CONTRIBUTING.md`](CONTRIBUTING.md).

## ⚖️ License

Licensed under [MPL-2.0](LICENSE). The bundled RAGFlow engine keeps its original
license — see [`NOTICE`](NOTICE).

<div align="center">

**If agents_memory is useful to you, give it a ⭐ so more people find it**

</div>
