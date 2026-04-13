# agents_memory Development Workflow Guide

**Daily development process and best practices**

---

## 📋 Table of Contents

- [Daily Development Workflow](#daily-development-workflow)
- [Git Workflow](#git-workflow)
- [Debugging Tips](#debugging-tips)
- [Performance Optimization](#performance-optimization)

---

## 🔄 Daily Development Workflow

### A Typical Day

#### 1. Start Work

```bash
# Pull latest code
cd /Users/xiaozhou/Desktop/repos/agents_memory
git pull origin main

# Check service status
cd ragflow/docker
docker compose ps
```

#### 2. Create Feature Branch

```bash
git checkout main
git checkout -b feature/new-functionality
```

#### 3. Development

```bash
# Develop in extensions/
cd extensions/custom-services/my-extension

# Python development
vim src/main.py

# Run tests
pytest tests/ -v
```

#### 4. Testing

```bash
# Run all tests
/run-tests

# Or run specific tests
pytest extensions/testing/unit/ -v
```

#### 5. Documentation Updates

```bash
# Update README
vim extensions/custom-services/my-extension/README.md

# Update CHANGELOG
vim CHANGELOG.md
```

#### 6. Commit

```bash
git add .
git commit -m "feat: add new functionality

- Implement feature X
- Add tests
- Update documentation"
```

#### 7. Push and Create PR

```bash
git push origin feature/new-functionality
```

Create Pull Request on GitHub

---

## 🌿 Git Workflow

### Branch Strategy

```
main (stable)
  ↑
  └─ feature/* (feature development)
  └─ fix/* (bug fixes)
  └─ sync/* (sync updates)
```

### Commit Convention

**Format**:
```
<type>(<scope>): <subject>

<body>

<footer>
```

**Types**:
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation update
- `refactor`: Refactoring
- `test`: Add tests
- `chore`: Build/toolchain update

**Example**:
```
feat(agent): add multi-agent collaboration

- Implement agent communication protocol
- Add task distribution logic
- Add collaborative decision making

Closes #123
```

### Pull Request Workflow

#### 1. Create PR

```bash
git checkout -b feature/my-feature
# Develop...
git push origin feature/my-feature
```

Create Pull Request on GitHub

#### 2. Code Review

- At least one maintainer review
- Provide improvement suggestions
- Discuss technical approach

#### 3. Revise and Improve

```bash
# Modify based on feedback
git checkout feature/my-feature
# Make changes...
git add .
git commit -m "address feedback"
git push origin feature/my-feature
```

#### 4. Merge

```bash
# After review approved
git checkout main
git pull origin main
git merge feature/my-feature
git push origin main
```

---

## 🐛 Debugging Tips

### Python Debugging

#### Using pdb

```python
import pdb; pdb.set_trace()

# Or use ipdb
import ipdb; ipdb.set_trace()
```

#### Using VS Code

Create `.vscode/launch.json`:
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

#### View Logs

```bash
# View all service logs
docker compose logs -f

# View specific service
docker compose logs -f ragflow-api

# View recent logs
docker compose logs --tail=100 ragflow-api
```

#### Enter Container

```bash
# Enter running container
docker compose exec ragflow-api bash

# View processes
docker compose top
```

### API Debugging

#### Using curl

```bash
# GET request
curl -X GET http://localhost:80/api/documents \
  -H "Authorization: Bearer $TOKEN"

# POST request
curl -X POST http://localhost:80/api/documents \
  -H "Content-Type: application/json" \
  -d '{"title": "Test"}'
```

#### Using httpie

```bash
# More friendly syntax
http GET http://localhost:80/api/documents \
  Authorization:$TOKEN

http POST http://localhost:80/api/documents \
  title="Test" content="..."
```

---

## ⚡ Performance Optimization

### Database Query Optimization

#### N+1 Problem

```python
# ❌ Problematic code
for document in documents:
    author = Author.get(document.author_id)  # N queries

# ✅ Optimized
documents = Document.select().prefetch(Author)
for document in documents:
    author = document.author  # No query needed
```

#### Batch Operations

```python
# ❌ Insert one by one
for item in items:
    db.insert(Item, item)

# ✅ Bulk insert
db.bulk_insert_mappings(Item, items)
```

### Caching Strategy

#### Using lru_cache

```python
from functools import lru_cache

@lru_cache(maxsize=128)
def get_document(doc_id: str) -> Document:
    """Cache document retrieval."""
    return Document.get(doc_id)
```

#### Using Redis

```python
import redis

r = redis.Redis()

def get_document(doc_id: str) -> Document:
    # Check cache first
    cached = r.get(f"doc:{doc_id}")
    if cached:
        return json.loads(cached)

    # Cache miss, query database
    doc = Document.get(doc_id)
    r.setex(f"doc:{doc_id}", 3600, json.dumps(doc))
    return doc
```

### Async Processing

#### Using asyncio

```python
import asyncio

async def fetch_multiple(ids):
    tasks = [fetch_doc(id) for id in ids]
    return await asyncio.gather(*tasks)
```

---

## 🧪 Testing Strategy

### Test-Driven Development

```python
# 1. Write test
def test_calculate():
    assert calculate(2, 3) == 5

# 2. Implement feature
def calculate(a, b):
    return a + b

# 3. Run test
pytest test_calculate.py
```

### Test Coverage

```bash
# View coverage
pytest --cov=extensions --cov-report=html

# Open report
open htmlcov/index.html
```

### Continuous Testing

```bash
# Watch file changes
pytest --watch
```

---

## 📊 Monitoring and Logging

### Application Logs

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)
logger.info("Application started")
```

### Performance Monitoring

```python
import time

def measure_time(func):
    def wrapper(*args, **kwargs):
        start = time.time()
        result = func(*args, **kwargs)
        end = time.time()
        print(f"{func.__name__} took {end - start:.2f}s")
        return result
    return wrapper

@measure_time
def my_function():
    # Implementation
    pass
```

---

## 🎯 Best Practices

### 1. Code Review Checklist

Before submitting code:
- [ ] Code follows standards
- [ ] Test coverage >= 80%
- [ ] Documentation updated
- [ ] No hardcoded configuration
- [ ] No debug print statements

### 2. Documentation Updates

- Update documentation within 1 week after code changes
- Create ADR for major changes
- Keep CHANGELOG.md synchronized

### 3. Regular Sync

- Sync RAGFlow updates monthly
- Check upstream security updates
- Evaluate impact of new features

---

## 📚 Related Documentation

- [Development Guide](../../DEVELOPMENT.md)
- [Upgrade Guide](../../UPGRADE_GUIDE.md)
- [Contributing Guide](../../CONTRIBUTING.md)
- [Extension Index](../README.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
