---
name: agents-memory
description: agents_memory project development skill set - RAGFlow secondary development framework, managing fork, updates, tests, and documentation
origin: agents-memory
---

# agents_memory Development Skills

## Project Overview

agents_memory is a secondary development framework based on RAGFlow, adopting a modular architecture:
- **ragflow/**: Fork of RAGFlow official code (can sync via upstream)
- **extensions/**: Secondary development extensions (custom services, integrations, tests)
- **claude-code-skills/**: Claude Code skill set, managing the entire project lifecycle

## Core Skills

### 1. RAGFlow Fork Management
Manage RAGFlow fork synchronization with upstream:
- `/sync-upstream` - Fetch and merge latest code from upstream
- `/list-upstream-changes` - View upstream changelog
- `/resolve-conflicts` - Guidance for handling merge conflicts
- `/test-merge` - Test merged code
- `/generate-merge-changelog` - Generate merge changelog

### 2. Development Workflow
agents_memory development process:
- `/dev-setup` - Initialize development environment
- `/run-tests` - Run test suite
- `/build-extension` - Build custom extensions

### 3. Documentation Management
Project documentation maintenance:
- `/update-docs` - Update project documentation
- `/check-adr` - View architecture decision records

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
│   ├── claude-code-skills/           # Claude Code skills (this file)
│   ├── custom-services/              # Custom services
│   │   ├── langchain_agent/          # LangChain Agent wrapper
│   │   └── knowledge/                # Knowledge base + Vue frontend
│   ├── integrations/                 # Third-party integrations
│   │   └── supabase/                 # Supabase integration
│   ├── testing/                      # Testing infrastructure
│   │   ├── e2e/                      # E2E tests
│   │   ├── integration/              # Integration tests
│   │   └── scripts/                  # Test scripts
│   └── docs/                         # Extension documentation
│       ├── architecture/             # Architecture Decision Records (ADR)
│       ├── guides/                   # Development guides
│       └── api/                      # API documentation
│
├── scripts/                          # Project-level scripts
│   ├── sync-upstream.sh              # Sync upstream script
│   ├── test-upstream-merge.sh        # Test merge script
│   └── generate-merge-changelog.sh   # Generate changelog script
│
├── docs/                             # Project-level documentation
│   ├── README.md                     # Project main documentation
│   ├── DEVELOPMENT.md                # Development guide
│   ├── UPGRADE_GUIDE.md              # Upgrade guide
│   └── CONTRIBUTING.md               # Contributing guide
│
└── .claude/                          # Claude Code configuration
    ├── CLAUDE.md                     # Project-level configuration
    ├── skills/                       # Skill links
    └── rules/                        # Project rules
```

## Development Standards

### 1. RAGFlow Fork Management Rules
- **ragflow/** is an independent git repository (your fork)
- Has two remotes:
  - `origin`: Your GitHub fork
  - `upstream`: Official RAGFlow repository (https://github.com/infiniflow/ragflow.git)
- **Never modify code directly in ragflow/**
  - If you need to modify RAGFlow, create a branch in your fork
  - Document all changes in CHANGELOG.md
  - Consider submitting PR to official repository

### 2. Extension Development Rules
- All custom code must be in the `extensions/` directory
- Each extension must have an independent README.md
- Must include tests (unit tests + integration tests)
- Follow project-level coding standards

### 3. Documentation Update Rules
- Update relevant documentation within 1 week after code changes
- Use ADR (Architecture Decision Record) to document architecture decisions
- Keep CHANGELOG.md synchronized

### 4. Git Workflow
```
# Sync upstream
cd ragflow
git fetch upstream
git checkout main
git merge upstream/main
git push origin main

# Create feature branch (in agents_memory root directory)
git checkout -b feature/my-extension
```

## Testing Strategy

- **Unit Tests**: pytest
- **Integration Tests**: Docker Compose
- **E2E Tests**: Playwright
- **Coverage Target**: 80%+

## Related Skills

- `ragflow-updater` - RAGFlow fork management and synchronization
- `agents-memory-dev` - Development workflow

## Quick Start

### Initial Setup
```bash
# 1. Clone your agents_memory repository
git clone https://github.com/YOUR_USERNAME/agents_memory.git
cd agents_memory

# 2. Configure upstream for ragflow/
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git
git fetch upstream

# 3. Run development environment setup
cd ..
bash scripts/setup-development.sh
```

### Sync Upstream Updates
```bash
# Use skill
/sync-upstream

# Or manually execute
cd ragflow
git fetch upstream
git checkout main
git merge upstream/main
# Resolve conflicts (if any)
git push origin main
```

## FAQ

### Q: How to modify RAGFlow core functionality?
A: Create a branch in ragflow/, commit changes to your fork after modification. Document all changes and consider submitting PR to the official repository.

### Q: How to sync upstream updates?
A: Use `/sync-upstream` skill, or manually execute merge process.

### Q: What to do if tests fail?
A: Check logs, run specific tests, review extension documentation.

### Q: How to create a new extension?
A: Create a new directory in `extensions/custom-services/` or `extensions/integrations/`, add README.md and tests.

## Reference Resources

- [RAGFlow Official Documentation](https://github.com/infiniflow/ragflow)
- [Development Guide](../docs/DEVELOPMENT.md)
- [Upgrade Guide](../docs/UPGRADE_GUIDE.md)
- [Extension Index](../extensions/docs/README.md)
