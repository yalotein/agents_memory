# RAGFlow Agent Documentation

Welcome to the RAGFlow Agent documentation hub. This site contains organized documentation for developers, operators, and contributors.

## Documentation Structure

```
docs/
├── plans/           # Architecture and reorganization plans
├── reports/          # Dependency baselines and analysis reports
├── adr/             # Architecture Decision Records
├── runbooks/         # Operational procedures and troubleshooting
├── modules/          # Module-specific documentation
├── operations/       # Deployment and operations guides
├── proposals/        # Design proposals (LangChain agent, etc.)
├── guides/           # How-to guides (startup, migration, etc.)
├── assets/
│   └── screenshots/  # Screenshot assets (consolidated)
└── develop/          # Development internals
    ├── SECONDARY_DEV_CHANGELOG.md  ← diff vs upstream RAGFlow v0.21.1
    ├── api-internals/
    └── knowledge-subsystem/
```

## Quick Links

- **Development** → See [modules/README.md](modules/README.md)
- **Operations** → See [operations/README.md](operations/README.md)
- **Architecture Decisions** → See [adr/000-template.md](adr/000-template.md)
- **Current Plans** → See [plans/](../plans/)
- **Secondary Development Changelog** → See [develop/SECONDARY_DEV_CHANGELOG.md](develop/SECONDARY_DEV_CHANGELOG.md)

## Documentation Types

| Type | Location | Description |
|------|----------|-------------|
| **Plans** | `plans/*.md` | Architecture and reorganization proposals |
| **Reports** | `reports/*.md` | Dependency baselines, analysis reports |
| **ADRs** | `adr/*.md` | Architecture Decision Records (what & why) |
| **Runbooks** | `runbooks/*.md` | Step-by-step operational procedures |
| **Modules** | `modules/*.md` | Per-module guides and API docs |
| **Operations** | `operations/*.md` | Deployment, monitoring, maintenance |

## For Contributors

When adding new documentation:
1. **Plans** → Add to `plans/` with clear status (Draft/Active/Completed)
2. **ADRs** → Use `adr/000-template.md` for architecture decisions
3. **Runbooks** → Use `runbooks/_template.md` for operational procedures
4. **Modules** → Update relevant module in `modules/`
5. **Ownership** → Always include owner and last-verified date

## Maintenance

- [Dependency Baseline](reports/dependency-baseline.md) - Last verified: 2026-04-02
- [AGENTS.md](../AGENTS.md) - Project overview and conventions

---

**Last Updated:** 2026-04-02
**Doc Owner:** @rebeccaz4
