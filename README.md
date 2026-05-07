# agents_memory

RAGFlow Secondary Development Framework - A modular, maintainable, and extensible AI knowledge base system with Multi-Agent communication support.

## Project Overview

agents_memory is a secondary development framework based on RAGFlow, adopting a modular architecture that separates RAGFlow core code from custom extensions to achieve:

- ✅ **Clean Code Organization** - Separation of RAGFlow core code and custom extensions
- ✅ **Painless Upstream Synchronization** - Manage upstream updates through GitHub fork
- ✅ **Extensible Plugin System** - All custom code in `extensions/` directory
- ✅ **A2A Communication** - Agent-to-Agent protocol for multi-agent collaboration
- ✅ **Comprehensive Documentation System** - Architecture decisions, development guides, API documentation
- ✅ **Automated Testing Process** - Unit, integration, and E2E tests

## Project Structure

```
agents_memory/
├── ragflow/                          # RAGFlow fork (official code)
│   ├── .git/                         # Your fork's git history
│   ├── api/                          # RAGFlow API
│   ├── rag/                          # RAGFlow core
│   ├── agent/                        # RAGFlow Agent
│   ├── web/                          # RAGFlow frontend
│   └── ...
│
├── extensions/                       # Secondary development extensions
│   ├── a2a/                          # A2A (Agent-to-Agent) communication module
│   │   ├── models.py                 # A2A request/response models
│   │   ├── registry.py               # Agent registry & service discovery
│   │   ├── server.py                 # A2A HTTP server
│   │   └── client.py                 # A2A HTTP client
│   ├── claude-code-skills/           # Claude Code skills
│   ├── custom-services/              # Custom services
│   │   ├── langchain_agent/          # LangChain Agent wrapper
│   │   │   ├── a2a_handlers.py       # A2A action handlers
│   │   │   └── api.py                # FastAPI with A2A mounted
│   │   └── knowledge/                # Knowledge base + Vue frontend
│   ├── integrations/                 # Third-party integrations
│   │   └── supabase/                 # Supabase integration
│   ├── orchestration/                # Multi-agent orchestration
│   ├── testing/                      # Testing infrastructure
│   └── docs/                         # Extension documentation
│
├── config/                           # Configuration files
│   └── agents.yaml                   # Agent registry & ACL configuration
│
├── scripts/                          # Project-level scripts
├── docs/                             # Project-level documentation
└── .claude/                          # Claude Code configuration
```

## Quick Start

### 1. Clone the Project

```bash
git clone https://github.com/YOUR_USERNAME/agents_memory.git
cd agents_memory
```

### 2. Configure RAGFlow Fork

```bash
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git
git fetch upstream
cd ..
```

### 3. Set Up Development Environment

```bash
bash scripts/setup-development.sh
```

### 4. Start Services

```bash
# Start RAGFlow core services
cd ragflow/docker
docker compose up -d

# Start custom extensions
cd ../../extensions/custom-services
docker compose up -d
```

### 5. Access Services

- RAGFlow: http://localhost:80
- Vue Frontend: http://localhost:3001
- API Documentation: http://localhost:80/docs

## Core Features

### 1. A2A (Agent-to-Agent) Communication

Direct HTTP-based communication protocol between AI agents:

```bash
# Call another agent's capability
curl -X POST http://ragflow-agent:8008/a2a/call \
  -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
  -H "X-Request-ID: req-001" \
  -H "X-Caller-Agent: agent_b" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_type": "ragflow_agent",
    "action": "query_knowledge",
    "params": {"query": "How to use Python?"}
  }'
```

**Supported Actions:**
- `health_check` - Agent health status
- `list_mcp_tools` - List available RAGFlow MCP tools
- `call_mcp_tool` - Call any RAGFlow MCP tool
- `query_knowledge` - Knowledge base query
- `rag_chat` - RAG-powered conversation
- `write_plan` - Write plan to docs/plans/
- `write_learning` - Write learning notes

See [docs/plans/A2A_DEPLOYMENT_COMPLETE.md](docs/plans/A2A_DEPLOYMENT_COMPLETE.md) for details.

### 2. RAGFlow Upstream Synchronization

Use Claude Code skills to automatically sync upstream updates:

```bash
# Check upstream changes
/list-upstream-changes

# Sync latest version
/sync-upstream

# Test merge
/test-merge

# Generate changelog
/generate-merge-changelog
```

Or manually execute:

```bash
cd ragflow
git fetch upstream
git checkout main
git merge upstream/main
# Resolve conflicts (if any)
git push origin main
```

### 2. Extension Development

All custom code is in the `extensions/` directory:

```bash
# Create new extension
mkdir -p extensions/custom-services/my-extension
cd extensions/custom-services/my-extension
# Add code, tests, documentation...

# Build extension
/build-extension my-extension

# Test extension
/run-tests --extension my-extension
```

### 3. Testing

```bash
# Run all tests
/run-tests

# Run specific tests
pytest extensions/testing/unit/ -v

# Generate coverage report
pytest --cov=extensions --cov-report=html
```

## Documentation

- [Development Guide](docs/DEVELOPMENT.md) - Development environment setup, coding standards
- [Contributing Guide](docs/CONTRIBUTING.md) - Contribution workflow
- [Upgrade Guide](docs/UPGRADE_GUIDE.md) - RAGFlow upstream synchronization process
- [A2A Integration Plan](docs/plans/A2A_INTEGRATION_PLAN.md) - A2A implementation plan
- [A2A Deployment Complete](docs/plans/A2A_DEPLOYMENT_COMPLETE.md) - A2A deployment guide
- [Multi-Agent Deployment Plan](docs/plans/MULTI_AGENT_DEPLOYMENT_PLAN.md) - Multi-agent architecture
- [Extension Index](extensions/docs/README.md) - Custom extension documentation

## Claude Code Skills

agents_memory includes a Claude Code skill set for automating development workflows:

- **agents-memory** - Main skill, project overview and workflows
- **ragflow-updater** - RAGFlow fork management and synchronization
- **agents-memory-dev** - Development workflows

See [extensions/claude-code-skills/README.md](extensions/claude-code-skills/)

## Tech Stack

- **RAGFlow**: Official RAGFlow v0.14+
- **LangChain**: Custom Agent implementation with LangGraph
- **A2A Protocol**: Agent-to-Agent HTTP communication
- **FastAPI**: A2A server framework
- **Vue 3**: Knowledge base frontend
- **Supabase**: Auth, database, and RLS
- **Docker**: Containerized deployment
- **Python**: 3.10+
- **Node.js**: 18+

## Development Standards

### 1. RAGFlow Fork Management Rules

- **ragflow/** is an independent git repository (your fork)
- Has two remotes: `origin` (your fork) and `upstream` (official repository)
- **Never modify code directly in ragflow/**
- If modifications are needed, create a branch in your fork and document in CHANGELOG.md

### 2. Extension Development Rules

- All custom code must be in the `extensions/` directory
- Each extension must have an independent README.md
- Must include tests (unit tests + integration tests)
- Follow project-level coding standards

### 3. Documentation Update Rules

- Update relevant documentation within 1 week after code changes
- Use ADR (Architecture Decision Record) to document architecture decisions
- Keep CHANGELOG.md synchronized

## Testing Strategy

- **Unit Tests**: pytest
- **Integration Tests**: Docker Compose
- **E2E Tests**: Playwright
- **Coverage Target**: 80%+

## FAQ

### Q: How to modify RAGFlow core functionality?

A: Create a branch in ragflow/, commit changes to your fork after modification. Document all changes and consider submitting a PR to the official repository.

### Q: How to sync upstream updates?

A: Use the `/sync-upstream` skill, or manually execute the merge process. See [Upgrade Guide](docs/UPGRADE_GUIDE.md) for details.

### Q: How to create a new extension?

A: Create a new directory in `extensions/custom-services/` or `extensions/integrations/`, add README.md and tests.

### Q: What to do if tests fail?

A: Check logs, run specific tests, review extension documentation. Use `/run-tests --verbose` for detailed output.

## Contributing

Contributions are welcome! Please read the [Contributing Guide](docs/CONTRIBUTING.md).

## License

Apache 2.0 (inherited from RAGFlow)

## Acknowledgments

- [RAGFlow](https://github.com/infiniflow/ragflow) - Excellent RAG engine
- [Claude Code](https://claude.ai/code) - AI-assisted development tool

## Contact

- GitHub: [YOUR_USERNAME/agents_memory](https://github.com/YOUR_USERNAME/agents_memory)
- Issues: [GitHub Issues](https://github.com/YOUR_USERNAME/agents_memory/issues)

---

**Last Updated:** 2026-05-07
