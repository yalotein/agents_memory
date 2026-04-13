# agents_memory Extension Index

The **agents_memory** project includes multiple custom extensions that are separated from the RAGFlow core code for easy maintenance and upgrades.

## 📚 Extension List

### 🎯 Custom Services

#### 1. LangChain Agent
- **Path**: `extensions/custom-services/langchain_agent/`
- **Function**: LangChain Agent implementation with multiple specialized engineer agents
- **Status**: ✅ Completed
- **Documentation**: [README](../custom-services/langchain_agent/README.md)

**Features:**
- Multi-role agent system (Agent Engineer, Backend Engineer, Frontend Engineer, QA Engineer)
- LangGraph state management
- Supabase integration (chat history, memory management)
- MCP (Model Context Protocol) integration
- Complete test suite

**Tech Stack:**
- Python 3.10+
- LangChain
- LangGraph
- Supabase

#### 2. Knowledge Frontend
- **Path**: `extensions/custom-services/knowledge/`
- **Function**: Vue 3 frontend for knowledge base management system
- **Status**: ✅ Completed
- **Documentation**: [README](../custom-services/knowledge/README.md)

**Features:**
- Vue 3 + TypeScript
- Vite build tool
- Knowledge base CRUD operations
- Document management
- Tag system
- Integration with RAGFlow API

### 🔌 Third-Party Integrations

#### 3. Supabase
- **Path**: `extensions/integrations/supabase/`
- **Function**: Supabase backend service integration
- **Status**: ✅ Completed
- **Documentation**: [README](../integrations/supabase/README.md)

**Features:**
- PostgreSQL database
- Authentication service
- Realtime subscriptions
- Storage service
- Docker Compose deployment
- Complete initialization scripts

**Use Cases:**
- Persistent storage for LangChain Agent
- Chat history management
- Agent state caching
- User authentication

### 🧪 Testing Infrastructure

#### 4. MCP Test
- **Path**: `extensions/testing/e2e/mcp_test/`
- **Function**: MCP (Model Context Protocol) integration testing
- **Status**: ✅ In Progress
- **Documentation**: [README](../testing/e2e/mcp_test/README.md)

**Test Coverage:**
- MCP tool invocation tests
- PDF document processing tests
- RAGFlow API integration tests
- Tool matrix validation

## 📖 Extension Documentation

### Quick Start
- [Getting Started Guide](guides/getting-started.md) - 5-minute quick setup for agents_memory project

### Architecture Documentation
- [ADR-001: Why Fork Instead of Submodule](architecture/ADR-001-ragflow-fork.md) - Architecture decision: Why choose Fork model
- [ADR-002: Extension Modular Architecture](architecture/ADR-002-extension-structure.md) - Architecture design of the extension system

### Development Guides
- [Development Workflow](guides/development-workflow.md) - Daily development process and best practices
- [Deployment Guide](guides/deployment-guide.md) - Production environment deployment manual

### API Documentation
- [Custom API Endpoints](api/custom-endpoints.md) - Custom APIs added by agents_memory
- [Extension Points](api/extension-points.md) - Extension interfaces and plugin system

## 🚀 Quick Start

### 1. View Extensions
```bash
# List all extensions
ls extensions/custom-services/
ls extensions/integrations/
```

### 2. Start Extension Services
```bash
# Start LangChain Agent
cd extensions/custom-services/langchain_agent
python -m langchain_agent

# Start Knowledge Frontend
cd extensions/custom-services/knowledge/frontend-vue
npm install
npm run dev

# Start Supabase
cd extensions/integrations/supabase
docker compose up -d
```

### 3. Test Extensions
```bash
# Test LangChain Agent
pytest extensions/custom-services/langchain_agent/tests/

# Test MCP integration
bash extensions/testing/e2e/mcp_test/run_test.sh
```

## 🔧 Extension Development

### Create New Extension

```bash
# 1. Create extension directory
mkdir -p extensions/custom-services/my-extension

# 2. Create basic structure
cd extensions/custom-services/my-extension
mkdir src tests docs

# 3. Create README.md
cat > README.md << 'EOF'
# My Extension

## Feature Description
...

## Installation
...

## Usage
...

## Testing
...
EOF

# 4. Initialize project
# Python extension
touch src/__init__.py
touch requirements.txt

# Node.js extension
npm init -y

# 5. Build extension
/build-extension my-extension
```

## 📊 Extension Status

| Extension | Status | Test Coverage | Documentation |
|-----------|--------|----------------|----------------|
| LangChain Agent | ✅ Complete | 80%+ | ✅ Complete |
| Knowledge Frontend | ✅ Complete | Pending | ✅ Complete |
| Supabase | ✅ Complete | Pending | ✅ Complete |
| MCP Test | 🔄 In Progress | N/A | 🔄 In Progress |

## 🤝 Contribution Guidelines

### Contributing to Existing Extensions

1. **Review Extension Documentation**: Understand the extension's functionality and structure
2. **Run Tests**: Ensure existing tests pass
3. **Create Branch**: `git checkout -b feature/my-improvement`
4. **Write Code**: Follow project coding standards
5. **Add Tests**: Ensure new features have test coverage
6. **Update Documentation**: Update README and related documentation
7. **Submit PR**: Include clear description

### Creating New Extensions

1. **Propose**: Discuss extension ideas in Issues
2. **Design**: Consider integration approach with RAGFlow
3. **Implement**: Write code and tests
4. **Document**: Create complete README
5. **Submit**: Create PR with all documentation

## 📞 Getting Help

- **Review Extension README**: Each extension has detailed documentation
- **Review Project Guides**: [../../docs/DEVELOPMENT.md](../../docs/DEVELOPMENT.md)
- **Review Skill Documentation**: [../claude-code-skills/SKILL.md](../claude-code-skills/SKILL.md)
- **Submit Issue**: Raise questions on GitHub

## 📝 Extension Maintenance

### Maintainer Responsibilities

- Keep code updated
- Fix bugs
- Respond to issues
- Review PRs
- Update documentation

### Extension Lifecycle

1. **Proposal Phase**: Discuss extension feasibility
2. **Development Phase**: Implement features and tests
3. **Stable Phase**: Production use
4. **Maintenance Phase**: Bug fixes and minor improvements
5. **Deprecation Phase**: Notify users to migrate to alternatives

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
