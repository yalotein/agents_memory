# agents_memory Extension Points Documentation

**Extension interfaces and plugin system in the agents_memory project**

---

## 📋 Overview

agents_memory provides multiple extension points that allow developers to add custom functionality without modifying core code.

---

## 🎯 Extension Point Types

### 1. Agent Extension Points

**Location**: `extensions/custom-services/`

**Interface**: AgentExtension

**Example**:
```python
from agents_memory.agent import AgentExtension

class MyCustomAgent(AgentExtension):
    def __init__(self, config: dict):
        self.config = config

    def initialize(self):
        """Initialize Agent"""
        pass

    def process(self, query: str) -> dict:
        """Process query"""
        result = self.call_llm(query)
        return result

    def call_ragflow(self, query: str) -> dict:
        """Call RAGFlow API"""
        # Custom RAGFlow call logic
        pass
```

### 2. Integration Extension Points

**Location**: `extensions/integrations/`

**Interface**: IntegrationExtension

**Example**:
```python
from agents_memory.integration import IntegrationExtension

class MyIntegration(IntegrationExtension):
    def __init__(self, config: dict):
        self.config = config

    def connect(self):
        """Connect to external service"""
        pass

    def sync_data(self):
        """Synchronize data"""
        pass

    def disconnect(self):
        """Disconnect"""
        pass
```

### 3. Test Extension Points

**Location**: `extensions/testing/`

**Interface**: TestExtension

**Example**:
```python
import pytest
from agents_memory.testing import TestExtension

class MyTest(TestExtension):
    @pytest.fixture
    def setup(self):
        """Test setup"""
        return {"data": "test"}

    @pytest.mark.asyncio
    async def test_async_feature(self):
        """Async test"""
        result = await async_function()
        assert result == "success"
```

---

## 🔌 Specific Extension Points

### 1. Custom Agent Tools

**Extension Point**: LangChain Agent Tools

**Interface**:
```python
from langchain.tools import BaseTool

class CustomTool(BaseTool):
    name = "custom_tool"
    description = "A custom tool for specific task"

    def _run(self, query: str) -> str:
        # Tool implementation
        return f"Processed: {query}"
```

**Registration**:
```python
from extensions.custom-services.langchain_agent import LangchainAgent

agent = LangchainAgent()
agent.add_tool(CustomTool())
```

### 2. Custom Knowledge Base Processor

**Extension Point**: Document Processing Pipeline

**Interface**:
```python
from rag.app import DocumentProcessor

class CustomProcessor(DocumentProcessor):
    def process(self, document: Document) -> Document:
        # Custom processing logic
        document.metadata["custom_field"] = "value"
        return document
```

**Registration**:
```python
from rag.app import register_processor

register_processor("custom", CustomProcessor())
```

### 3. Custom API Endpoint

**Extension Point**: FastAPI Routes

**Interface**:
```python
from fastapi import APIRouter

router = APIRouter(prefix="/api/custom")

@router.get("/endpoint")
async def custom_endpoint():
    return {"data": "custom"}
```

**Registration**:
```python
from rag.api.app import app

app.include_router(router)
```

### 4. Custom Database Model

**Extension Point**: SQLAlchemy Model

**Interface**:
```python
from api.db import Base

class CustomModel(Base):
    __tablename__ = "custom_models"

    id = Column(Integer, primary_key=True)
    name = Column(String)
    metadata = Column(JSON)
```

**Migration**:
```python
alembic.revision('create_custom_model')
```

---

## 🛠️ Extension Development Templates

### Agent Extension Template

```python
# extensions/custom-services/my-agent/my_agent.py
from agents_memory.agent import AgentExtension

class MyAgent(AgentExtension):
    """My custom Agent"""

    def __init__(self, config: dict):
        super().__init__(config)
        self.name = "my-agent"

    def initialize(self):
        """Initialize"""
        # Load model
        # Configure tools
        pass

    def process(self, query: str) -> dict:
        """Process query"""
        # Call RAGFlow
        # Use tools
        return result
```

**Configuration File**:
```yaml
# config/my-agent.yaml
name: my-agent
model: gpt-4
temperature: 0.7
tools:
  - custom_tool
  - ragflow_search
```

### Integration Extension Template

```python
# extensions/integrations/my-integration/my_integration.py
from agents_memory.integration import IntegrationExtension

class MyIntegration(IntegrationExtension):
    """My custom integration"""

    def __init__(self, config: dict):
        super().__init__(config)
        self.endpoint = config["endpoint"]

    def connect(self):
        """Connect to external service"""
        import requests
        self.client = requests.Session()

    def sync_data(self):
        """Synchronize data"""
        response = self.client.get(self.endpoint)
        return response.json()
```

**Configuration File**:
```yaml
# config/my-integration.yaml
endpoint: https://api.example.com
auth:
  type: bearer
  token: ${API_TOKEN}
sync_interval: 3600
```

---

## 🔌 Plugin System

### Plugin Registration

```python
from agents_memory.plugin import PluginManager

plugin_manager = PluginManager()

# Register agent plugin
plugin_manager.register_agent("my-agent", MyAgent)

# Register integration plugin
plugin_manager.register_integration("my-integration", MyIntegration)

# Register test plugin
plugin_manager.register_test("my-test", MyTest)
```

### Plugin Loading

```python
# Auto-load plugins
plugin_manager.discover_plugins()

# Manually load plugin
plugin_manager.load_plugin("my-agent")
```

---

## 📊 Inter-Extension Communication

### Agent Communication

```python
# Agent A calls Agent B
from agents_memory.agent import AgentRegistry

agent_a = AgentRegistry.get("agent-a")
agent_b = AgentRegistry.get("agent-b")

# Send message
response = agent_b.send_message("task_data")
```

### Event System

```python
from agents_memory.events import EventBus

event_bus = EventBus()

# Subscribe to events
@event_bus.subscribe("document.uploaded")
def on_document_uploaded(event):
    print(f"Document uploaded: {event.document_id}")

# Publish event
event_bus.publish("document.uploaded", {"document_id": "doc-123"})
```

---

## 🎯 Best Practices

### 1. Interface Design

- **Simple First**: Keep interfaces simple and easy to use
- **Complete Documentation**: Provide clear documentation and examples
- **Error Handling**: Proper error handling and logging

### 2. Test Coverage

- **Unit Tests**: Test core extension functionality
- **Integration Tests**: Test integration with RAGFlow
- **E2E Tests**: Test complete user flows

### 3. Configuration Management

- **Environment Variables**: Use environment variables for configuration
- **Configuration Files**: Provide YAML configuration files
- **Default Values**: Reasonable default configurations

### 4. Version Compatibility

- **API Versioning**: Use API version control
- **Backward Compatibility**: Maintain backward compatibility
- **Migration Path**: Provide clear migration paths

---

## 📚 Related Documentation

- [Custom Endpoints Documentation](custom-endpoints.md)
- [Extension Index](../README.md)
- [Development Guide](../../DEVELOPMENT.md)
- [ADR-002: Extension Architecture](../architecture/ADR-002-extension-structure.md)

---

## 🆘 Create New Extension

### Quick Start

```bash
# 1. Create extension directory
mkdir -p extensions/custom-services/my-extension

# 2. Create extension files
cd extensions/custom-services/my-extension
touch __init__.py
touch main.py
touch config.yaml
touch README.md

# 3. Implement extension
# Edit main.py

# 4. Test extension
mkdir tests
touch test_main.py

# 5. Build extension
/build-extension my-extension
```

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
