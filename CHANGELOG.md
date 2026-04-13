# Changelog

All notable changes to the agents_memory project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Initial modular extension architecture
- Claude Code skills integration
- LangChain Agent extension
- Knowledge management frontend (Vue)
- Supabase integration
- Comprehensive documentation

## [0.1.0] - 2026-04-13

### Added
- Fork-based architecture with RAGFlow v0.14.0
- Modular extension system in `extensions/` directory
- Claude Code skills for automation:
  - `/sync-upstream` - RAGFlow upstream synchronization
  - `/run-tests` - Test automation
  - `/list-upstream-changes` - Change detection
  - `/resolve-conflicts` - Conflict resolution guidance
- Custom services:
  - LangChain Agent with RAGFlow integration
  - Knowledge management with Vue frontend
  - Supabase integration for auth and data
- Testing infrastructure:
  - Unit tests with pytest
  - Integration tests
  - E2E tests with Playwright
- Docker Compose configurations:
  - Base configuration (docker-compose.yml)
  - Development overrides (docker-compose.dev.yml)
  - Production configuration (docker-compose.prod.yml)
- Documentation:
  - Quick start guide
  - Development workflow guide
  - Deployment guide
  - Extension points documentation
  - Custom API endpoints documentation
  - ADR-001: Why Fork RAGFlow
  - ADR-002: Modular Extension Architecture

### Changed
- Restructured project to separate RAGFlow core from custom extensions
- Migrated from git submodule to fork-based architecture

### Documentation
- Created comprehensive documentation in `extensions/docs/`
- Added API documentation for custom endpoints
- Added extension development guides

---

## RAGFlow Version History

This project tracks RAGFlow upstream versions. Below is the history of RAGFlow versions integrated:

### RAGFlow v0.14.0 (Current Base)
- Initial fork point
- Date: 2026-04-10

### Future Updates
When merging new RAGFlow versions, add entries here:

```markdown
### RAGFlow v0.XX.0 (YYYY-MM-DD)
- Merge upstream changes
- Breaking changes: [list]
- New features: [list]
- Bug fixes: [list]
```

---

## Migration Guide

### From 0.0.x to 0.1.0

If you have a development setup from before the fork migration:

1. **Backup your work**
   ```bash
   cp -r agents_memory agents_memory.backup
   ```

2. **Update your remote**
   ```bash
   cd ragflow
   git remote add upstream https://github.com/infiniflow/ragflow.git
   git fetch upstream
   ```

3. **Move custom extensions**
   ```bash
   # If you have custom code in ragflow/, move it to extensions/
   mkdir -p extensions/custom-services/my-extension
   # Move your files...
   ```

4. **Update environment variables**
   ```bash
   cp ragflow/.env.example ragflow/.env
   # Edit .env with your configuration
   ```

5. **Restart services**
   ```bash
   docker compose down
   docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
   ```

---

## Contributors

- @frankji-groundcontrol - Project lead

---

## Links

- [GitHub Repository](https://github.com/frankji-groundcontrol/agents_memory)
- [RAGFlow Upstream](https://github.com/infiniflow/ragflow)
- [Documentation](./extensions/docs/)

---

**Note:** For RAGFlow-specific changelogs, see [RAGFlow Releases](https://github.com/infiniflow/ragflow/releases)
