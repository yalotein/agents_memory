<div align="center">

<img src="ragflow/web/public/logo.svg" alt="agents_memory" width="180"/>

# agents_memory

**The agent that remembers. Self-hosted RAG + memory for your team.**

[![License: MPL-2.0](https://img.shields.io/badge/License-MPL--2.0-blue.svg)](LICENSE)
[![Self-hosted](https://img.shields.io/badge/Deployment-Self--hosted-4c1)](docs/architecture/overview.md)
[![Powered by RAGFlow](https://img.shields.io/badge/Engine-RAGFlow%20v0.21.1-1a73e8)](https://github.com/infiniflow/ragflow)

[Quick Start](#-quick-start) · [Features](#-features) · [How It Works](#-how-it-works) · [Docs](docs/architecture/README.md) · [Issues](https://github.com/yalotein/agents_memory/issues)

[中文文档](README_zh.md)

**📺 agents_memory in 36 seconds** (sign in → home → ask in chat → streamed cited answer):

![agents_memory demo video](docs/assets/demo-video/demo.mp4)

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
- 🕵️ **An investigation workbench** — record findings, ruled-out directions, and the basis for conclusions; pick the thread up next session
- 🔌 **An MCP server** — call memory and retrieval tools straight from Claude Code / Cursor
- 🕸️ **A multi-agent foundation** — the A2A protocol lets agents collaborate, with tenancy and permission isolation built in

<!-- 📸 TODO(you): screenshots below are real machine captures — replace with your own polished shots anytime -->
| Knowledge base | Chat assistant (build trace + stats with every answer) |
|---|---|
| ![datasets](docs/assets/screenshots/datasets.png) | ![chat](docs/assets/screenshots/chat-conversation.png) |
| **Files & parsing management** | **Agent list** |
| ![dataset files](docs/assets/screenshots/dataset-files.png) | ![agents](docs/assets/screenshots/agents.png) |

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
| Claim provenance (replayable audit chain) | ❌ | 🟡 partial | ❌ | ❌ | ✅ `provenance_for` |
| Compressed recall (what matters / decided / still open) | ❌ | 🟡 | ❌ | ❌ | ✅ `recall_investigation` |
| Built-in knowledge base (parsing / chunking / retrieval / chat UI) | ❌ bring your own | ❌ bring your own | 🟡 basic | ❌ bring your own | ✅ RAGFlow v0.21.1 |
| Agent workflow canvas (48 operators / templates) | ❌ | ❌ | ✅ | 🟡 LangGraph | ✅ |
| Ready-to-use web UI | ❌ | 🟡 paid cloud | ✅ | ❌ | ✅ |
| Multi-tenancy + API-key isolation | ✅ cloud | ✅ | 🟡 | ❌ | ✅ built-in, self-hosted |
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
- Built-in search tools: DuckDuckGo, Wikipedia, ArXiv, PubMed, Bing, Google Scholar, Tavily, SearXNG…
- Agent template gallery: start from ready-made templates
- Run logs and a debugging panel

### 4. Search apps
- Standalone search-engine-style UI scoped to chosen knowledge bases
- Mind-map style result organization, highlighted document preview
- Shareable and embeddable too

### 5. Agent memory ⭐ the differentiator
- **Investigation-grade memory verbs**: `start_investigation` → `record_finding` / `record_ruled_out` / `record_claim_provenance` → `recall_investigation`
- **Compressed recall**: returns "what matters now / decided / still open / why" — not a raw transcript
- **Defensible conclusions**: `provenance_for(claim)` returns the full evidence chain behind a conclusion
- Ruled-out tracking: `what_have_we_ruled_out` prevents re-treading dead ends

### 6. MCP server
- Use the memory tools directly in MCP-capable clients like **Claude Code / Cursor**
- API-key authentication (`sk_am_` prefix, only hashes stored)

### 7. Platform
- **Multi-tenancy + team collaboration**: member management, scoped permissions
- **Model management**: OpenAI-compatible endpoints and vendor factories, organized by chat / embedding / rerank / TTS
- **Prompt template** management
- **Admin console**: service status, user management (enterprise extensions: whitelist, roles, monitoring)
- **HTTP API + Python SDK**: everything is programmable

## 🚀 Quick start

### Prerequisites

- CPU ≥ 4 cores, RAM ≥ 16 GB, disk ≥ 50 GB
- Docker ≥ 24 (with compose), Docker Compose ≥ v2.26
- An initialized **Supabase-compatible Postgres** (Supabase cloud, self-hosted Supabase, or [Pigsty](https://pigsty.cc) all work)

### Three steps

```bash
# 1. Clone
git clone https://github.com/yalotein/agents_memory.git
cd agents_memory

# 2. Generate the secrets file (secrets.env, git-ignored)
./scripts/gen_secrets.sh
#    Edit secrets.env: SUPABASE_URL / SUPABASE_ANON_KEY / model API keys, etc.
#    Field reference: SECRETS.md

# 3. Migrate the database and start
python -m extensions.memory.migrate        # create the agents_memory schema
bash scripts/start_all.sh                  # RAGFlow(9380) + MCP(9382) + orchestrator(8009)
```

Open **http://localhost:9222** — register an account and create your first knowledge base.

#### Accessing from another machine?

Services bind to localhost by default. Three common approaches:

```bash
# A. SSH port forwarding (no firewall changes, safest)
#    run this on your laptop:
ssh -L 9222:localhost:9222 user@server
#    then open http://localhost:9222 locally

# B. LAN access — bind the frontend/backend to 0.0.0.0 and open the firewall
#    umi dev listens on 0.0.0.0:9222; the RAGFlow API (9380) already does
ufw allow 9222/tcp   # recommended only inside a LAN/VPN

# C. Reverse proxy + TLS (production)
#    Nginx / Caddy proxying https://your-domain to 127.0.0.1:9222 and 127.0.0.1:9380
```

> 💡 The frontend dev server (umi dev) has non-obvious startup requirements (Node 20,
> stdin kept open) — see
> [`docs/plans/2026-08-26-bring-up-backend-for-web.md`](docs/plans/2026-08-26-bring-up-backend-for-web.md).

### Using the memory MCP from Claude Code / Cursor

```jsonc
// mcpServers config — secrets injected via secrets.env, never inlined in JSON
{
  "mcpServers": {
    "agents_memory": {
      "command": "bash",
      "args": ["-lc", "set -a; . secrets.env; set +a; exec python -m extensions.memory"],
      "cwd": "/absolute/path/to/agents_memory"
    }
  }
}
```

Then just tell your AI client: "Open an investigation, record findings as you go,
and give me conclusions with their evidence."

## 🧠 How it works

```mermaid
flowchart TB
    subgraph client["Your entry points"]
        UI["Web UI (9222)"]
        CC["Claude Code / Cursor<br/>(MCP)"]
    end
    subgraph platform["agents_memory"]
        ORCH["LangChain orchestrator (8009)<br/>owns memory · auth · audit"]
        MEM["Memory MCP (9382)<br/>start_investigation / record_finding / recall"]
        RF["RAGFlow engine (9380)<br/>parse · retrieve · chat · agent"]
        A2A["A2A protocol<br/>agent ↔ agent"]
    end
    DB[("Supabase / Pigsty Postgres<br/>memory · tenancy · audit")]

    UI --> RF
    CC --> MEM
    ORCH --> RF
    ORCH --> DB
    MEM --> DB
    RF --> A2A
```

**Memory ≠ Artifact**: agent memory (sessions, facts, conclusions, audit) belongs to
the orchestrator and lives in Supabase/Postgres; business artifacts (parsed documents,
chunks, vectors) belong to the RAGFlow engine. The two layers stay decoupled and scale
independently. Full architecture in
[`docs/architecture/overview.md`](docs/architecture/overview.md).

## 🧪 Tests

```bash
pip install -e .[dev]
ruff check .
pytest                                                  # unit + gate tests
docker compose -f docker-compose.test.yml up -d --build # A2A multi-agent test fleet
python tests/test_real_a2a.py                           # end-to-end A2A suite
```

## 🗺️ Roadmap

- [ ] Land the LangGraph orchestrator core on main
- [ ] Stronger hybrid recall (vector + structured) for memory
- [ ] One-click sign-in (Supabase GoTrue SSO channels)
- [ ] Admin monitoring dashboards (enterprise extension)
- [ ] One-command full-stack Docker orchestration

## 🌍 Community & support

- 📖 Architecture & component status: [`docs/architecture/`](docs/architecture/README.md)
- 🧭 Analyst walkthrough: [`docs/RUNBOOK_ANALYST_DOGFOOD.md`](docs/RUNBOOK_ANALYST_DOGFOOD.md)
- 🔐 Secrets management: [`SECRETS.md`](SECRETS.md)
- 🐛 Issues: open a GitHub issue

PRs welcome! See [`CONTRIBUTING.md`](CONTRIBUTING.md).

## ⚖️ License

Licensed under [MPL-2.0](LICENSE). The bundled RAGFlow engine keeps its original
license — see [`NOTICE`](NOTICE).

<div align="center">

**If agents_memory is useful to you, give it a ⭐ so more people find it**

</div>
