# agents_memory Project Knowledge

## Project Overview

agents_memory is a secondary development framework based on RAGFlow, adopting a modular architecture.

**Core Features:**
- ragflow/ is a GitHub fork (can sync upstream)
- extensions/ contains all custom extensions
- Uses Claude Code skills to manage development workflow

## Project Structure

```
agents_memory/
├── ragflow/                          # RAGFlow fork
│   ├── .git/                         # Your fork's git history
│   ├── api/, rag/, agent/, web/      # RAGFlow core code
│   └── ...                           # Other RAGFlow files
│
├── extensions/                       # Secondary development extensions
│   ├── claude-code-skills/           # Claude Code skills
│   ├── custom-services/              # Custom services
│   │   ├── langchain_agent/          # LangChain Agent
│   │   └── knowledge/                # Knowledge base + Vue frontend
│   ├── integrations/                 # Third-party integrations
│   │   └── supabase/                 # Supabase integration
│   ├── testing/                      # Testing infrastructure
│   └── docs/                         # Extension documentation
│
├── scripts/                          # Project-level scripts
│   ├── sync-upstream.sh              # Sync upstream
│   ├── test-upstream-merge.sh        # Test merge
│   └── generate-merge-changelog.sh   # Generate changelog
│
├── docs/                             # Project-level documentation
│   ├── README.md                     # Project main documentation
│   ├── DEVELOPMENT.md                # Development guide
│   ├── UPGRADE_GUIDE.md              # Upgrade guide
│   └── CONTRIBUTING.md               # Contributing guide
│
└── .claude/                          # Claude Code configuration
    ├── CLAUDE.md                     # This file
    ├── skills/                       # Skill links
    └── rules/                        # Project rules
```

## Core Skills

agents_memory uses a Claude Code skill set:

### 1. RAGFlow Update Management
- `/sync-upstream` - Fetch and merge from upstream
- `/list-upstream-changes` - View upstream changes
- `/resolve-conflicts` - Conflict resolution guidance
- `/test-merge` - Test merged code
- `/generate-merge-changelog` - Generate changelog

### 2. Development Workflow
- `/dev-setup` - Set up development environment
- `/run-tests` - Run tests
- `/build-extension` - Build extension
- `/update-docs` - Update documentation

## Development Standards

### 1. RAGFlow Fork Management Rules

**Most Important Rule:**
- ⚠️ **Never modify code directly in ragflow/**
- ragflow/ is an independent git repository (your fork)
- Has two remotes:
  - `origin`: Your GitHub fork
  - `upstream`: Official RAGFlow repository (https://github.com/infiniflow/ragflow.git)

**If you need to modify RAGFlow:**
1. Create a branch in ragflow/
2. Modify code
3. Document all changes in CHANGELOG.md
4. Consider submitting a PR to the official repository

### 2. Extension Development Rules

- **All custom code must be in the `extensions/` directory**
- Each extension must have an independent README.md
- Must include tests (unit tests + integration tests)
- Follow project-level coding standards

### 3. Documentation Update Rules

- Update relevant documentation within 1 week after code changes
- Use ADR (Architecture Decision Record) to document architecture decisions
- Keep CHANGELOG.md synchronized

## Git Workflow

### Sync Upstream
```bash
cd ragflow
git fetch upstream
git checkout main
git merge upstream/main
# Resolve conflicts (if any)
git push origin main
```

### Create Feature Branch (in agents_memory root directory)
```bash
git checkout -b feature/my-extension
```

## Testing Strategy

- **Unit Tests**: pytest
- **Integration Tests**: Docker Compose
- **E2E Tests**: Playwright
- **Coverage Target**: 80%+

## Common Commands

### Development
```bash
# Set up development environment
bash scripts/setup-development.sh

# Start RAGFlow core services
cd ragflow/docker && docker compose up -d

# Start custom extensions
cd extensions/custom-services && docker compose up -d
```

### Testing
```bash
# Run all tests
pytest extensions/testing/ -v

# Run specific tests
pytest extensions/testing/unit/ -v

# Generate coverage report
pytest --cov=extensions --cov-report=html
```

### Sync Upstream
```bash
# Check upstream changes
cd ragflow && git log HEAD..upstream/main --oneline

# Sync latest version
bash scripts/sync-upstream.sh

# Test merge
bash scripts/test-upstream-merge.sh

# Generate changelog
bash scripts/generate-merge-changelog.sh v0.14.0 v0.15.0
```

## High-Risk File List

The following files require special attention when syncing upstream:

| File Path | Risk Level | Description |
|-----------|------------|-------------|
| `ragflow/docker/docker-compose.yml` | 🔴 High | Docker configuration changes |
| `ragflow/api/db/models/` | 🔴 High | Data model changes |
| `ragflow/rag/app/` | 🟡 Medium | RAG application logic |
| `ragflow/agent/component/` | 🟡 Medium | Agent components |
| `ragflow/conf/` | 🟡 Medium | Configuration files |

## FAQ

### Q: How to modify RAGFlow core functionality?
A: Create a branch in ragflow/, commit changes to your fork after modification. Document all changes and consider submitting a PR to the official repository.

### Q: How to sync upstream updates?
A: Use the `/sync-upstream` skill, or manually execute the merge process.

### Q: What to do if tests fail?
A: Check logs, run specific tests, review extension documentation.

### Q: How to create a new extension?
A: Create a new directory in `extensions/custom-services/` or `extensions/integrations/`, add README.md and tests.

## Related Skills

- `ragflow-updater` - RAGFlow fork management and synchronization
- `agents-memory-dev` - Development workflows

## Related Documentation

- [Project Main Documentation](../README.md)
- [Development Guide](../docs/DEVELOPMENT.md)
- [Upgrade Guide](../docs/UPGRADE_GUIDE.md)
- [Extension Index](../extensions/docs/README.md)

## Project History

- **2026-04-13**: Project restructure, adopted Fork mode
- **2026-04-10**: Initial version, based on RAGFlow v0.14.0

---

**Last Updated:** 2026-04-13
