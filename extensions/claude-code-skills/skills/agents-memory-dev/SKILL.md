---
name: agents-memory-dev
description: agents_memory development workflow - environment setup, testing, building, documentation management
origin: agents-memory
---

# agents_memory Development Workflow

## Features

Manage the development process of the agents_memory project:
1. Development environment initialization
2. Test execution
3. Extension building
4. Documentation management
5. Code review preparation

## Slash Commands

### `/dev-setup`

**Purpose:** Initialize development environment

**Workflow:**
1. Check prerequisites (Docker, Python, Node.js)
2. Configure ragflow/ remotes
3. Install dependencies
4. Initialize database
5. Start development services

**Example:**
```bash
User: /dev-setup
Agent: Starting development environment setup...
       ✅ Docker installed (v24.0.0)
       ✅ Python installed (v3.10.0)
       ✅ Node.js installed (v18.0.0)
       Configuring ragflow remote...
       Installing dependencies...
       Starting services...
       ✅ Development environment ready!
       Visit http://localhost:80 to view RAGFlow
       Visit http://localhost:3001 to view Vue frontend
```

### `/run-tests`

**Purpose:** Run test suite

**Test Levels:**
1. **Unit Tests** - Quick verification of code logic
2. **Integration Tests** - Verify module interactions
3. **E2E Tests** - Verify complete user flows
4. **Extension Tests** - Verify custom extensions

**Options:**
- `--unit`: Only run unit tests
- `--integration`: Only run integration tests
- `--e2e`: Only run E2E tests
- `--extension <name>`: Test specific extension
- `--coverage`: Generate coverage report

**Example:**
```bash
User: /run-tests
Agent: Running complete test suite...
       Unit tests (pytest)...
       ✅ 245/245 passed
       Integration tests (Docker Compose)...
       ✅ 12/12 passed
       E2E tests (Playwright)...
       ✅ 8/10 passed
       Extension tests...
       ✅ langchain_agent: 15/15 passed
       ✅ supabase: 8/8 passed
       Total coverage: 82.3%
```

### `/build-extension`

**Purpose:** Build custom extensions

**Supported Extensions:**
- `langchain_agent` - LangChain Agent wrapper
- `knowledge` - Knowledge base + Vue frontend
- `supabase` - Supabase integration

**Workflow:**
1. Check extension directory
2. Install extension dependencies
3. Build frontend (if needed)
4. Run extension tests
5. Generate build artifacts

**Example:**
```bash
User: /build-extension langchain_agent
Agent: Building langchain_agent extension...
       Checking dependencies...
       Installing Python packages...
       Running tests...
       ✅ 15/15 tests passed
       Generating Docker image...
       ✅ Image built: langchain-agent:latest
       Build complete!
```

### `/update-docs`

**Purpose:** Update project documentation

**Documentation Types:**
1. **Project-level docs** - README.md, DEVELOPMENT.md, etc.
2. **Extension docs** - extensions/docs/
3. **API docs** - Auto-generate API documentation
4. **Architecture decisions** - Create ADR

**Workflow:**
1. Scan code changes
2. Identify documentation that needs updates
3. Auto-generate API documentation
4. Prompt for manual updates

**Example:**
```bash
User: /update-docs
Agent: Scanning code changes...
       Found documentation that needs updating:
       📝 extensions/custom-services/langchain_agent/README.md
          - Added optimization_nodes.py
       📝 docs/DEVELOPMENT.md
          - Updated testing process
       📝 extensions/docs/api/agent-api.md
          - New API endpoints
       Generating API documentation...
       ✅ API documentation updated
       Please manually update README files
```

### `/check-adr`

**Purpose:** View architecture decision records

**Example:**
```bash
User: /check-adr
Agent: Architecture Decision Records (ADR):
       ADR-001: Using Fork instead of Submodule
       - Decision: Use GitHub fork to manage RAGFlow
       - Reason: More flexible merge control
       - Impact: Requires manual conflict resolution

       ADR-002: Extension Modular Architecture
       - Decision: Place custom code in extensions/
       - Reason: Separate from RAGFlow core code
       - Impact: Facilitates upstream sync

       Create new ADR? Use /create-adr
```

### `/create-adr`

**Purpose:** Create new architecture decision record

**Template:**
```markdown
# ADR-XXX: [Title]

## Status
[Proposed/Accepted/Deprecated]

## Context
[Describe current situation and problem]

## Decision
[Describe decision made]

## Reason
[Explain why this decision was made]

## Impact
[Describe impact of this decision]

## Alternatives
[List other alternatives considered]
```

## Development Environment Setup

### Prerequisites
- Docker >= 24.0.0
- Docker Compose >= v2.26.1
- Python >= 3.10
- Node.js >= 18
- Git

### Initial Setup

```bash
# 1. Clone repository
git clone https://github.com/YOUR_USERNAME/agents_memory.git
cd agents_memory

# 2. Configure ragflow remote
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git
git fetch upstream
cd ..

# 3. Run setup script
bash scripts/setup-development.sh

# 4. Start RAGFlow core services
cd ragflow/docker
docker compose -f docker-compose-base.yml up -d

# 5. Start custom extensions
cd ../../extensions/custom-services
docker compose up -d
```

### Verify Installation

```bash
# Check service status
docker ps

# Access services
# RAGFlow: http://localhost:80
# Vue frontend: http://localhost:3001
# API docs: http://localhost:80/docs
```

## Development Workflow

### 1. Create Feature Branch
```bash
git checkout -b feature/<feature-name>
```

### 2. Development
- Develop in `extensions/`
- Don't modify `ragflow/` directly
- If you need to modify RAGFlow, create a branch in ragflow/
- Follow coding standards

### 3. Testing
```bash
# Run all tests
/run-tests

# Run specific tests
pytest extensions/testing/unit/

# Run extension tests
/run-tests --extension langchain_agent
```

### 4. Documentation Update
```bash
# Update extension README
# Create ADR (if architecture changes)
# Update CHANGELOG.md
```

### 5. Code Review Preparation
```bash
# Run linter
flake8 extensions/
black extensions/

# Run type checking
mypy extensions/

# Generate coverage report
pytest --cov=extensions --cov-report=html
```

### 6. Commit
```bash
git add .
git commit -m "feat: add <feature-description>"
git push origin feature/<feature-name>
```

## Coding Standards

### Python
- Follow PEP 8
- Use type hints
- Write docstrings (Google style)
- Max line length: 100

**Example:**
```python
def process_document(document: Document) -> ProcessedResult:
    """Process a document and return the result.

    Args:
        document: The document to process.

    Returns:
        ProcessedResult: The processing result.

    Raises:
        ValueError: If document is invalid.
    """
    # Implementation
    pass
```

### JavaScript/TypeScript
- Follow ESLint configuration
- Use TypeScript
- Write JSDoc

**Example:**
```typescript
/**
 * Processes a document and returns the result.
 * @param {Document} document - The document to process.
 * @returns {ProcessedResult} The processing result.
 * @throws {Error} If document is invalid.
 */
function processDocument(document: Document): ProcessedResult {
  // Implementation
}
```

### General
- Clear naming
- Modular design
- Single responsibility principle
- DRY (Don't Repeat Yourself)

## Testing

### Unit Tests
```bash
# Run all unit tests
pytest extensions/testing/unit/ -v

# Run specific file
pytest extensions/testing/unit/test_agent.py -v

# Generate coverage report
pytest extensions/testing/unit/ --cov=extensions --cov-report=html
```

### Integration Tests
```bash
# Use Docker Compose
cd ragflow/docker
docker compose -f docker-compose-test.yml up --abort-on-container-exit

# Or run integration test script
bash scripts/test-integration.sh
```

### E2E Tests
```bash
# Use Playwright
pytest extensions/testing/e2e/ --browser=chromium

# Generate test report
pytest extensions/testing/e2e/ --html=report.html
```

## Extension Development

### Create New Extension

```bash
# 1. Create extension directory
mkdir -p extensions/custom-services/my-extension

# 2. Create extension structure
cd extensions/custom-services/my-extension
mkdir -p src tests docs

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

## Development
...
EOF

# 4. Create main code file
touch src/__init__.py
touch src/main.py

# 5. Create tests
touch tests/test_main.py

# 6. Build extension
/build-extension my-extension
```

### Extension Checklist

Each extension must include:
- [ ] README.md - Feature description, installation, usage
- [ ] Source code - in `src/` or root directory
- [ ] Tests - in `tests/`
- [ ] Configuration files - if needed
- [ ] Dockerfile - if needed
- [ ] Dependency declaration - requirements.txt or package.json

## Code Review Checklist

Before submitting code:
- [ ] Extension has independent README.md
- [ ] Test coverage >= 80%
- [ ] Documentation updated
- [ ] CHANGELOG.md updated
- [ ] Follow coding standards
- [ ] No direct modifications to ragflow/ (unless necessary)
- [ ] Linter passes
- [ ] Type checking passes
- [ ] All tests pass
- [ ] Created ADR (if architecture changes)

## Release Process

### 1. Prepare Release
```bash
# Update version number
# Update CHANGELOG.md
# Run complete tests
/run-tests
```

### 2. Create Release Branch
```bash
git checkout -b release/v0.2.0
```

### 3. Build and Test
```bash
# Build all extensions
for ext in langchain_agent knowledge supabase; do
  /build-extension $ext
done

# Run complete tests
/run-tests
```

### 4. Merge to Main
```bash
git checkout main
git merge release/v0.2.0
```

### 5. Tag and Release
```bash
git tag -a v0.2.0 -m "Release v0.2.0"
git push origin main --tags
```

### 6. Generate Release Notes
```bash
# Generate from CHANGELOG.md
python scripts/generate-release-notes.py v0.2.0
```

## FAQ

### Q: How to debug RAGFlow core code?
A: Create a debug branch in ragflow/, modify code and test locally.

### Q: How to use RAGFlow API in extensions?
A: Import RAGFlow modules:
```python
import sys
sys.path.append('/path/to/ragflow')
from rag.app import retrieve
```

### Q: How to handle RAGFlow version compatibility?
A: Declare compatible RAGFlow version in extension's README.md.

### Q: What to do if tests fail?
A:
1. Check test logs
2. Run specific tests: `pytest tests/test_failing.py -v`
3. Use pdb for debugging
4. Review extension documentation

## Related Skills

- `ragflow-updater` - RAGFlow fork management
- `testing-automation` - Test automation

## Related Documentation

- [Development Guide](../../../docs/DEVELOPMENT.md)
- [Testing Strategy](../../../docs/TESTING.md)
- [Extension Index](../../../extensions/docs/README.md)

## Related Scripts

- `scripts/setup-development.sh` - Development environment setup
- `scripts/test-upstream-merge.sh` - Test script
- `scripts/run-all-tests.sh` - Run all tests
