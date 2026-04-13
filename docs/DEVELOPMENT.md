# agents_memory Development Guide

**Version**: v0.1.0
**Last Updated**: 2026-04-13

---

## 📋 Table of Contents

- [Environment Setup](#environment-setup)
- [Development Workflow](#development-workflow)
- [Coding Standards](#coding-standards)
- [Testing Strategy](#testing-strategy)
- [Debugging Tips](#debugging-tips)
- [Common Questions](#common-questions)

---

## 🔧 Environment Setup

### Prerequisites

```bash
# Check versions
docker --version      # >= 24.0.0
docker compose version  # >= v2.26.1
python3 --version     # >= 3.10
node --version        # >= 18
git --version
```

### Initialize Project

```bash
# 1. Clone repository
git clone https://github.com/frankji-groundcontrol/agents_memory.git
cd agents_memory

# 2. Configure RAGFlow upstream
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git
git fetch upstream
cd ..

# 3. Run setup script
bash scripts/setup-development.sh

# 4. Start RAGFlow core services
cd ragflow/docker
docker compose up -d

# 5. Verify services
curl http://localhost:80/api/health
```

### Recommended Development Tools

**IDE:**
- VS Code + Python extension
- PyCharm Professional

**Essential Extensions:**
- Python
- Pylance
- Docker
- GitLens
- Claude Code

**Optional Tools:**
- Postman (API testing)
- DBeaver (database management)
- jq (JSON processing)

---

## 🔄 Development Workflow

### 1. Create Feature Branch

```bash
# Create from main branch
git checkout main
git pull origin main
git checkout -b feature/<feature-name>

# Or use Claude Code
/checkout feature/<feature-name>
```

### 2. Development

**Develop in extensions/:**
```bash
# Create new extension
mkdir -p extensions/custom-services/my-extension
cd extensions/custom-services/my-extension

# Python extension
touch __init__.py
touch main.py
touch requirements.txt

# Node.js extension
npm init -y
```

**⚠️ Important Rules:**
- ❌ Do not modify `ragflow/` directory directly
- ✅ All custom code in `extensions/`
- ✅ If you need to modify RAGFlow, create a branch in ragflow/
- ✅ Document all changes in CHANGELOG.md

### 3. Testing

```bash
# Unit tests
pytest extensions/testing/unit/ -v

# Integration tests
pytest extensions/testing/integration/ -v

# E2E tests
pytest extensions/testing/e2e/ -v

# Or use Claude Code
/run-tests
```

### 4. Documentation Updates

```bash
# Update extension README
vim extensions/custom-services/my-extension/README.md

# Create ADR (if architectural change)
vim extensions/docs/architecture/ADR-xxx.md

# Update CHANGELOG.md
vim CHANGELOG.md
```

### 5. Commit

```bash
# View changes
git status
git diff

# Stage files
git add .

# Commit
git commit -m "feat: add my extension

- Implement feature X
- Add tests for feature X
- Update documentation"

# Push
git push origin feature/<feature-name>
```

---

## 📐 Coding Standards

### Python

**Follow PEP 8:**
```python
# Good example
class MyService:
    """My service class."""

    def __init__(self, config: dict):
        """Initialize the service.

        Args:
            config: Service configuration.

        Raises:
            ValueError: If config is invalid.
        """
        self.config = config

    def process(self, data: dict) -> dict:
        """Process data.

        Args:
            data: Input data.

        Returns:
            Processed data.
        """
        result = {}
        # Implementation
        return result
```

**Type Hints:**
```python
from typing import List, Dict, Optional

def fetch_documents(
    limit: int = 10,
    offset: int = 0,
    filters: Optional[Dict[str, any]] = None
) -> List[Document]:
    """Fetch documents with pagination."""
    pass
```

**Docstrings (Google Style):**
```python
def calculate_similarity(text1: str, text2: str) -> float:
    """Calculate similarity between two texts.

    Args:
        text1: First text.
        text2: Second text.

    Returns:
        Similarity score between 0 and 1.

    Raises:
        ValueError: If texts are empty.
    """
    pass
```

### JavaScript/TypeScript

**Use TypeScript:**
```typescript
interface Document {
  id: string;
  title: string;
  content: string;
  metadata?: Record<string, any>;
}

async function fetchDocument(id: string): Promise<Document> {
  const response = await fetch(`/api/documents/${id}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch document: ${id}`);
  }
  return await response.json();
}
```

**ESLint Configuration:**
```json
{
  "extends": [
    "eslint:recommended",
    "plugin:@typescript-eslint/recommended"
  ],
  "rules": {
    "@typescript-eslint/explicit-function-return-type": "warn",
    "no-console": "warn"
  }
}
```

### General Standards

**Naming Conventions:**
```python
# File names: lowercase, underscore separated
my_service.py

# Class names: CamelCase
class MyService:

# Functions/variables: lowercase, underscore separated
def my_function():
my_variable = 123

# Constants: UPPERCASE, underscore separated
MAX_RETRIES = 3
```

**Code Organization:**
```python
# 1. Imports (standard library → third-party → local)
import os
import sys

import requests
from langchain import Agent

from . import utils
from .config import settings

# 2. Constants
MAX_ITEMS = 100

# 3. Classes/Functions
class MyClass:
    pass

def my_function():
    pass

# 4. main
if __name__ == "__main__":
    pass
```

---

## 🧪 Testing Strategy

### Unit Tests

**pytest Example:**
```python
# test_my_service.py
import pytest
from my_service import MyService

@pytest.fixture
def service():
    return MyService(config={"key": "value"})

def test_process_success(service):
    """Test successful processing."""
    data = {"input": "test"}
    result = service.process(data)
    assert result["status"] == "success"

def test_process_failure(service):
    """Test processing with invalid data."""
    data = {"input": None}
    with pytest.raises(ValueError):
        service.process(data)
```

**Running Tests:**
```bash
# Run all tests
pytest extensions/testing/unit/ -v

# Run specific file
pytest extensions/testing/unit/test_my_service.py -v

# Generate coverage report
pytest extensions/testing/unit/ --cov=extensions --cov-report=html

# View coverage
open htmlcov/index.html
```

### Integration Tests

**Docker Compose Testing:**
```bash
# Start test environment
cd ragflow/docker
docker compose -f docker-compose-test.yml up -d

# Run tests
pytest extensions/testing/integration/ -v

# Cleanup
docker compose -f docker-compose-test.yml down
```

### E2E Tests

**Playwright Example:**
```python
# test_e2e.py
from playwright.sync_api import Page, expect

def test_login(page: Page):
    """Test login flow."""
    page.goto("http://localhost:80")
    page.click("text=Login")
    page.fill("input[name='username']", "admin")
    page.fill("input[name='password']", "password")
    page.click("button[type='submit']")
    expect(page).to_have_url("http://localhost:80/dashboard")
```

**Running E2E Tests:**
```bash
# Install dependencies
npm install -g playwright
playwright install

# Run tests
pytest extensions/testing/e2e/ --browser=chromium

# Generate report
pytest extensions/testing/e2e/ --html=report.html
```

### Test Coverage Targets

- **Unit Tests**: >= 80%
- **Integration Tests**: >= 70%
- **E2E Tests**: Core paths 100%

---

## 🐛 Debugging Tips

### Python Debugging

**Using pdb:**
```python
import pdb; pdb.set_trace()

# Or use ipdb (more friendly)
import ipdb; ipdb.set_trace()
```

**VS Code Debug Configuration:**
```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "Python: Current File",
      "type": "debugpy",
      "request": "launch",
      "program": "${file}",
      "console": "integratedTerminal"
    }
  ]
}
```

### Docker Debugging

**View Logs:**
```bash
# View all service logs
docker compose logs -f

# View specific service
docker compose logs -f ragflow-api

# View recent logs
docker compose logs --tail=100 ragflow-api
```

**Enter Container:**
```bash
# Enter running container
docker compose exec ragflow-api bash

# View processes
docker compose top
```

### API Debugging

**Using curl:**
```bash
# GET request
curl -X GET http://localhost:80/api/documents \
  -H "Authorization: Bearer $TOKEN"

# POST request
curl -X POST http://localhost:80/api/documents \
  -H "Content-Type: application/json" \
  -d '{"title": "Test", "content": "..."}'
```

**Using httpie (more friendly):**
```bash
# GET
http GET http://localhost:80/api/documents \
  Authorization:$TOKEN

# POST
http POST http://localhost:80/api/documents \
  title="Test" content="..."
```

### Log Debugging

**Configure Log Levels:**
```python
import logging

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)
logger.debug("Debug message")
logger.info("Info message")
logger.error("Error message")
```

---

## 🔒 Security Best Practices

### Key Management

```python
# Use environment variables
import os
API_KEY = os.getenv("API_KEY")

# Or use python-dotenv
from dotenv import load_dotenv
load_dotenv()
API_KEY = os.getenv("API_KEY")
```

### SQL Injection Protection

```python
# Good practice: use parameterized queries
cursor.execute(
    "SELECT * FROM documents WHERE id = %s",
    (document_id,)
)

# ❌ Bad practice: string concatenation
cursor.execute(
    f"SELECT * FROM documents WHERE id = {document_id}"
)
```

### Input Validation

```python
from pydantic import BaseModel, validator

class DocumentInput(BaseModel):
    title: str
    content: str

    @validator('title')
    def title_must_not_be_empty(cls, v):
        if not v or not v.strip():
            raise ValueError('Title must not be empty')
        return v
```

---

## 🚀 Performance Optimization

### Database Queries

```python
# ❌ N+1 query problem
for document in documents:
    author = Author.get(document.author_id)  # N queries

# ✅ Use preloading
documents = Document.select().prefetch(Author)
for document in documents:
    author = document.author  # No query needed
```

### Caching Strategy

```python
from functools import lru_cache

@lru_cache(maxsize=128)
def get_document(doc_id: str) -> Document:
    """Cache document retrieval."""
    return Document.get(doc_id)
```

### Async Processing

```python
import asyncio

async def fetch_multiple_documents(ids: List[str]) -> List[Document]:
    """Fetch documents concurrently."""
    tasks = [fetch_document(id) for id in ids]
    return await asyncio.gather(*tasks)
```

---

## 📚 Common Questions

### Q: How to use RAGFlow API in development?

```python
import sys
sys.path.append('/path/to/ragflow')

from rag.app import retrieve
from api.db import StatusEnum

# Use RAGFlow features
results = retrieve("query", knowledge_base_id)
```

### Q: How to debug issues in Docker containers?

```bash
# View container logs
docker compose logs -f ragflow-api

# Enter container
docker compose exec ragflow-api bash

# Run commands in container
python -m pytest tests/

# Restart service
docker compose restart ragflow-api
```

### Q: How to handle database migrations?

```bash
# RAGFlow uses Alembic
cd ragflow
alembic upgrade head

# Or use Docker
docker compose exec ragflow-api alembic upgrade head
```

### Q: How to run specific tests?

```bash
# Run single test
pytest tests/test_my_service.py::test_function -v

# Run matching tests
pytest -k "test_process" -v

# Run in parallel
pytest -n auto
```

---

## 🎓 Learning Resources

### Official Documentation
- [RAGFlow Documentation](https://github.com/infiniflow/ragflow)
- [LangChain Documentation](https://python.langchain.com/)
- [Supabase Documentation](https://supabase.com/docs)

### Recommended Reading
- [Python PEP 8](https://peps.python.org/pep-0008/)
- [Effective Python](https://effectivepython.com/)
- [Clean Code](https://www.amazon.com/Clean-Code-Handbook-Software-Craftsmanship/dp/0132350882)

### Community
- [RAGFlow Discord](https://discord.gg/...)
- [LangChain Discord](https://discord.gg/...)
- [GitHub Discussions](https://github.com/frankji-groundcontrol/agents_memory/discussions)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
