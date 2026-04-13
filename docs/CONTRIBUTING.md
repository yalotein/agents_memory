# agents_memory Contributing Guide

**Version**: v0.1.0
**Last Updated**: 2026-04-13

---

## 🎯 Contributing Guide

Thank you for your interest in the agents_memory project! We welcome all forms of contributions.

---

## 📋 Table of Contents

- [Code of Conduct](#code-of-conduct)
- [How to Contribute](#how-to-contribute)
- [Development Workflow](#development-workflow)
- [Code Review](#code-review)
- [Commit Conventions](#commit-conventions)

---

## 🤝 Code of Conduct

### Our Pledge

To foster an open and welcoming environment, we pledge to:
- Respect differing viewpoints and experiences
- Use welcoming and inclusive language
- Focus on what is best for the community
- Show empathy towards other community members

### Unacceptable Behavior

- Use of sexualized language or imagery
- Personal or political attacks
- Public or private harassment
- Publishing others' private information without permission
- Other unprofessional or inappropriate conduct

---

## 🚀 How to Contribute

### Reporting Bugs

**When creating an Issue, please include:**
- Bug description
- Steps to reproduce
- Expected behavior
- Actual behavior
- Environment information (OS, Python version, etc.)
- Screenshots or logs

**Bug Report Template:**
```markdown
### Bug Description
Brief description of the bug

### Steps to Reproduce
1. Step 1
2. Step 2
3. ...

### Expected Behavior
What should happen

### Actual Behavior
What actually happened

### Environment Information
- OS: [e.g. macOS 14.0]
- Python: [e.g. 3.10.0]
- RAGFlow: [e.g. v0.21.1]
```

### Proposing New Features

**Before creating a Feature Request:**
1. Check if similar requests already exist
2. Consider if this feature fits the project
3. Think about implementation costs and benefits

**Feature Request Template:**
```markdown
### Feature Description
Brief description of the feature you want

### Problem Context
What problem does this feature solve?

### Proposed Solution
Your suggested solution

### Alternative Solutions
Other solutions considered

### Additional Information
Other relevant information or screenshots
```

### Submitting Code

#### Small Changes

For small changes (typos, bug fixes, minor improvements):
1. Fork the project
2. Create a branch
3. Make your changes
4. Submit a Pull Request

#### Large Changes

For large changes (new features, refactoring):
1. Create an Issue for discussion first
2. Get team feedback
3. Create a design document
4. Implement the feature
5. Submit a Pull Request

---

## 🔄 Development Workflow

### 1. Set Up Development Environment

```bash
# Fork the project
# Click the Fork button on GitHub

# Clone your fork
git clone https://github.com/YOUR_USERNAME/agents_memory.git
cd agents_memory

# Add upstream
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git

# Install dependencies
pip install -r requirements.txt
```

### 2. Create a Branch

```bash
# Create from main branch
git checkout main
git pull upstream main
git checkout -b feature/your-feature-name

# Or fix a bug
git checkout -b fix/your-bug-name
```

### 3. Start Development

**Coding Standards:**
- Follow PEP 8
- Use type hints
- Write docstrings
- Add tests

**Example:**
```python
def my_function(param1: str, param2: int) -> dict:
    """Brief description.

    Args:
        param1: Description of param1
        param2: Description of param2

    Returns:
        Description of return value
    """
    result = {}
    # Implementation
    return result
```

### 4. Write Tests

```python
# test_my_function.py
import pytest
from my_module import my_function

def test_my_function_success():
    """Test successful case."""
    result = my_function("test", 123)
    assert result["status"] == "success"

def test_my_function_failure():
    """Test failure case."""
    with pytest.raises(ValueError):
        my_function(None, 123)
```

### 5. Run Tests

```bash
# Run all tests
pytest tests/ -v

# Run specific tests
pytest tests/test_my_function.py -v

# Generate coverage report
pytest tests/ --cov=my_module --cov-report=html
```

### 6. Commit Code

**Commit Message Convention:**
```
<type>(<scope>): <subject>

<body>

<footer>
```

**Type:**
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation update
- `style`: Code formatting (does not affect functionality)
- `refactor`: Refactoring
- `test`: Add tests
- `chore`: Build/toolchain update

**Example:**
```
feat(langchain-agent): add optimization team agent

- Implement optimization team agent
- Add tests for optimization team
- Update documentation

Closes #123
```

### 7. Push to Your Fork

```bash
git push origin feature/your-feature-name
```

### 8. Create Pull Request

**PR Title:**
```
feat/langchain-agent): add optimization team agent
```

**PR Description:**
```markdown
## Change Description
Brief description of your changes

## Change Type
- [ ] Bug fix
- [x] New feature
- [ ] Breaking change
- [ ] Documentation update

## Testing
- [x] Unit tests
- [x] Integration tests
- [ ] E2E tests

## Checklist
- [x] Follow coding standards
- [x] Added tests
- [x] Updated documentation
- [x] All tests pass
- [x] No merge conflicts

## Related Issues
Closes #123

## Screenshots/Demos
(If there are UI changes, add screenshots or GIFs)
```

---

## 👀 Code Review

### Review Criteria

**Code Quality:**
- [ ] Follows project coding standards
- [ ] Code is clear and readable
- [ ] Appropriate comments
- [ ] No hardcoded configuration

**Test Coverage:**
- [ ] New features have tests
- [ ] Test coverage >= 80%
- [ ] Test cases are reasonable

**Documentation:**
- [ ] Updated relevant documentation
- [ ] Added necessary comments
- [ ] README accurately reflects changes

**Compatibility:**
- [ ] Does not break existing functionality
- [ ] Considered backward compatibility
- [ ] Error handling is appropriate

### Review Process

1. **Automated Checks**
   - CI/CD runs automatically
   - Code style checks
   - Test suite

2. **Manual Review**
   - At least one maintainer reviews
   - Provides improvement suggestions
   - Discusses technical approach

3. **Iteration**
   - Make changes based on feedback
   - Update tests
   - Resolve conflicts

4. **Merge**
   - Merge after approval
   - Executed by maintainer
   - Delete branch (optional)

---

## 📝 Commit Conventions

### Commit Message Format

```
<type>(<scope>): <subject>

<body>

<footer>
```

### Type Types

- **feat**: New feature
- **fix**: Bug fix
- **docs**: Documentation update
- **style**: Code formatting (does not affect functionality)
- **refactor**: Refactoring
- **perf**: Performance optimization
- **test**: Add tests
- **chore**: Build/toolchain update

### Subject

- Use present tense ("add" not "added")
- Start with lowercase letter
- No period at the end

### Body

- Explain "what" and "why"
- Not "how"
- Each line <= 72 characters

### Footer

- Reference related Issues
- List breaking changes
- Thank contributors

### Examples

**Good commit:**
```
feat(agent): add multi-agent collaboration

Implement multi-agent collaboration system where multiple
agents can work together on complex tasks.

- Add agent communication protocol
- Implement task distribution
- Add collaborative decision making

Closes #123
Breaking-change: Agent API requires new `collaborate` method
```

**Bad commits:**
```
update
fix bug
changes
```

---

## 🎨 Code Style

### Python

**Follow PEP 8:**
```python
# Good example
class MyService:
    """My service class."""

    MAX_RETRIES = 3

    def __init__(self, config: dict):
        self.config = config

    def process(self, data: dict) -> dict:
        """Process data."""
        result = {}
        # Implementation
        return result
```

**Use type hints:**
```python
from typing import List, Dict, Optional

def fetch_documents(
    limit: int = 10,
    filters: Optional[Dict[str, any]] = None
) -> List[Document]:
    """Fetch documents."""
    pass
```

### JavaScript/TypeScript

**Use ESLint:**
```typescript
interface Document {
  id: string;
  title: string;
}

async function fetchDocument(id: string): Promise<Document> {
  const response = await fetch(`/api/documents/${id}`);
  return await response.json();
}
```

---

## 🧪 Testing Guidelines

### Unit Tests

```python
# test_my_service.py
import pytest
from my_service import MyService

@pytest.fixture
def service():
    return MyService(config={})

def test_process_success(service):
    """Test successful processing."""
    result = service.process({"input": "test"})
    assert result["status"] == "success"
```

### Integration Tests

```python
# test_integration.py
import pytest
from api import app

@pytest.fixture
def client():
    return app.test_client()

def test_api_endpoint(client):
    """Test API endpoint."""
    response = client.get("/api/documents")
    assert response.status_code == 200
```

### Running Tests

```bash
# All tests
pytest tests/ -v

# Specific tests
pytest tests/test_my_service.py -v

# Coverage
pytest tests/ --cov=my_module --cov-report=html
```

---

## 📧 Contact Information

- **GitHub Issues**: [Submit an issue](https://github.com/frankji-groundcontrol/agents_memory/issues)
- **Discussions**: [Join discussions](https://github.com/frankji-groundcontrol/agents_memory/discussions)
- **Email**: your-email@example.com

---

## 📜 License

By contributing code, you agree that your contributions will be released under the **Apache 2.0** license.

---

## 🙏 Acknowledgments

Thank you to everyone who contributes to agents_memory!

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
