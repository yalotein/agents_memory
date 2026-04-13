# ADR-002: Extension Modular Architecture

**Status**: Accepted
**Date**: 2026-04-13
**Decision Maker**: agents_memory Team

---

## 📋 Context

The agents_memory project adopts a modular extension architecture, completely separating RAGFlow core code from custom extensions.

### Problem Background

Problems with traditional secondary development projects:
- ❌ Core code mixed with custom code
- ❌ Difficult upstream synchronization
- ❌ Hard to maintain and extend
- ❌ Unclear code boundaries

---

## 🎯 Decision

**Adopt modular extension architecture, completely separating RAGFlow core code from custom extensions**

### Architecture Design

```
agents_memory/
├── ragflow/              # RAGFlow Fork (core code)
│   ├── api/              # RAGFlow API
│   ├── rag/              # RAGFlow core
│   └── ...              # Other RAGFlow code
│
└── extensions/           # Custom extensions (completely independent)
    ├── custom-services/  # Custom services
    ├── integrations/     # Third-party integrations
    └── testing/         # Testing infrastructure
```

### Core Principles

1. **Physical Isolation**: ragflow/ and extensions/ completely separated
2. **Logical Independence**: Extensions don't directly depend on ragflow/ internal implementation
3. **API Communication**: Extensions interact with RAGFlow through APIs
4. **Loose Coupling**: Low coupling between extensions, can be developed independently

---

## 💡 Rationale

### 1. Facilitate Upstream Sync

**Before Separation:**
```
agents_memory/
├── ragflow_api.py        # Custom modifications
├── ragflow_agent.py      # Custom modifications
└── ...                  # Difficult to sync
```

**After Separation:**
```
agents_memory/
├── ragflow/              # Clean fork
└── extensions/          # Custom extensions
```

**Benefits:**
- ✅ ragflow/ is a clean fork
- ✅ Can directly merge upstream
- ✅ Conflict risk minimized

### 2. Modular Development

**Independent Extension Modules:**
```
extensions/
├── custom-services/
│   ├── langchain_agent/     # Independent service
│   └── knowledge/           # Independent frontend
└── integrations/
    └── supabase/            # Independent integration
```

**Benefits:**
- ✅ Each extension developed independently
- ✅ Each extension tested independently
- ✅ Each extension deployed independently

### 3. Clear Boundaries

**Clear Responsibility Division:**
- `ragflow/`: RAGFlow core functionality
- `extensions/`: Custom functionality
- `scripts/`: Automation scripts
- `docs/`: Project documentation

**Benefits:**
- ✅ Clear responsibilities
- ✅ Easy to understand
- ✅ Facilitates collaboration

---

## ⚖️ Trade-offs

### Advantages

1. **Simple Upstream Sync**: ragflow/ is a clean fork
2. **Flexible Extension Development**: Completely independent development environment
3. **Clear Code Organization**: Physical and logical separation
4. **Team Collaboration Friendly**: Clear module boundaries

### Disadvantages

1. **API Dependency**: Extensions depend on RAGFlow API
2. **Configuration Complexity**: Need to configure connections for multiple services
3. **Learning Curve**: Need to understand modular architecture

**Conclusion**: Advantages far outweigh disadvantages

---

## 🎯 Impact Analysis

### Impact on Development

**Advantages:**
- ✅ Developers can focus on specific modules
- ✅ Reduce code conflicts
- ✅ Improve development efficiency

**Challenges:**
- ⚠️ Need to understand inter-module communication
- ⚠️ Need additional integration testing

### Impact on Deployment

**Advantages:**
- ✅ Can deploy extensions independently
- ✅ Flexible extension combinations
- ✅ Easy to scale up and down

**Challenges:**
- ⚠️ Need to manage multiple services
- ⚠️ Network configuration complexity increases

### Impact on Maintenance

**Advantages:**
- ✅ Quick problem localization
- ✅ Controllable modification scope
- ✅ Lower maintenance cost

**Challenges:**
- ⚠️ Need to maintain inter-module interfaces
- ⚠️ API version management

---

## 🏗️ Implementation Details

### Extension Interface

**Standard Extension Interface:**
```python
class ExtensionBase:
    """Extension base class"""

    def __init__(self, config: dict):
        self.config = config

    def initialize(self):
        """Initialize extension"""
        pass

    def start(self):
        """Start extension"""
        pass

    def stop(self):
        """Stop extension"""
        pass
```

### API Communication

**Extension to RAGFlow Communication:**
```python
import requests

class MyExtension:
    def __init__(self, api_url: str):
        self.api_url = api_url

    def call_ragflow(self, endpoint: str, data: dict):
        """Call RAGFlow API"""
        response = requests.post(
            f"{self.api_url}/{endpoint}",
            json=data
        )
        return response.json()
```

---

## 📚 Related Documentation

- [ADR-001: Why Use Fork](ADR-001-ragflow-fork.md)
- [Extension Index](../README.md)
- [Development Guide](../../../docs/DEVELOPMENT.md)

---

## 🔄 Follow-up Actions

### Completed

- [x] Design modular architecture
- [x] Implement physical separation
- [x] Create extension interfaces

### Ongoing

- [ ] Optimize inter-extension communication
- [ ] Improve extension documentation
- [ ] Collect usage feedback

---

**Decision Date**: 2026-04-13
**Reviewer**: agents_memory Team
**Status**: ✅ Accepted and Implemented
