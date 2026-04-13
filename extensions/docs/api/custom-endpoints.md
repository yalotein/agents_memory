# agents_memory Custom API Endpoints Documentation

**Custom API endpoints in the agents_memory project**

---

## 📋 Overview

agents_memory adds several custom API endpoints on top of RAGFlow.

---

## 🔌 LangChain Agent API

### 1. Agent Chat Interface

#### POST /api/agent/chat

**Description**: Chat with LangChain Agent

**Request**:
```json
{
  "message": "What is machine learning?",
  "session_id": "optional-session-id",
  "config": {
    "model": "gpt-4",
    "temperature": 0.7
  }
}
```

**Response**:
```json
{
  "response": "Machine learning is...",
  "session_id": "abc-123",
  "metadata": {
    "model": "gpt-4",
    "tokens_used": 150
  }
}
```

**Example**:
```bash
curl -X POST http://localhost:80/api/agent/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Explain RAGFlow in simple terms",
    "config": {"model": "gpt-4"}
  }'
```

### 2. Agent Status Query

#### GET /api/agent/status

**Description**: Query Agent system status

**Response**:
```json
{
  "status": "running",
  "agents": {
    "agent_engineer": "active",
    "backend_engineer": "idle"
  },
  "memory": {
    "total_sessions": 10,
    "active_sessions": 3
  }
}
```

**Example**:
```bash
curl http://localhost:80/api/agent/status
```

### 3. Agent Optimization Interface

#### POST /api/agent/optimize

**Description**: Trigger Agent optimization process

**Request**:
```json
{
  "goal": "Optimize RAG pipeline",
  "context": "Current pipeline is slow"
}
```

**Response**:
```json
{
  "optimization_id": "opt-123",
  "status": "in_progress",
  "estimated_time": "5 minutes"
}
```

---

## 🗄️ Knowledge Management API

### 1. Create Knowledge Base

#### POST /api/knowledge-bases

**Description**: Create new knowledge base

**Request**:
```json
{
  "name": "My Knowledge Base",
  "description": "Technical documentation",
  "chunk_size": 512,
  "chunk_overlap": 50
}
```

**Response**:
```json
{
  "id": "kb-123",
  "name": "My Knowledge Base",
  "created_at": "2026-04-13T12:00:00Z"
}
```

### 2. Upload Document

#### POST /api/knowledge-bases/{kb_id}/documents

**Description**: Upload document to knowledge base

**Request**:
```bash
curl -X POST http://localhost:80/api/knowledge-bases/kb-123/documents \
  -F "file=@document.pdf"
```

**Response**:
```json
{
  "document_id": "doc-456",
  "filename": "document.pdf",
  "status": "processing"
}
```

### 3. Search Documents

#### GET /api/knowledge-bases/{kb_id}/search

**Description**: Search within knowledge base

**Request**:
```bash
curl "http://localhost:80/api/knowledge-bases/kb-123/search?q=machine%20learning"
```

**Response**:
```json
{
  "results": [
    {
      "document_id": "doc-456",
      "filename": "doc1.pdf",
      "score": 0.95,
      "chunk": "Machine learning is..."
    }
  ]
}
```

---

## 🔌 Supabase Integration API

### 1. Chat History

#### POST /api/chat/history

**Description**: Save chat history to Supabase

**Request**:
```json
{
  "session_id": "session-123",
  "messages": [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi there!"}
  ]
}
```

**Response**:
```json
{
  "saved": true,
  "timestamp": "2026-04-13T12:00:00Z"
}
```

### 2. Get Chat History

#### GET /api/chat/history/{session_id}

**Description**: Get session chat history

**Response**:
```json
{
  "session_id": "session-123",
  "messages": [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi there!"}
  ],
  "metadata": {
    "created_at": "2026-04-13T10:00:00Z",
    "updated_at": "2026-04-13T12:00:00Z"
  }
}
```

### 3. Agent State Cache

#### POST /api/agent/cache

**Description**: Cache Agent state

**Request**:
```json
{
  "agent_id": "agent-123",
  "state": {
    "current_task": "processing",
    "memory": {...}
  }
}
```

**Response**:
```json
{
  "cached": true,
  "ttl": 3600
}
```

---

## 🔐 Authentication and Authorization

### API Key Authentication

All APIs require API Key:

```bash
curl http://localhost:80/api/agent/status \
  -H "Authorization: Bearer YOUR_API_KEY"
```

### Get API Key

1. Login to RAGFlow admin interface
2. Go to Settings -> API Keys
3. Create new API Key

---

## 📊 API Version Control

### Current Version

**Version**: v0.1.0
**Base Path**: `/api/v1`
**Compatibility**: Backward compatible

### Version Strategy

- **Major**: Breaking changes
- **Minor**: New features (backward compatible)
- **Patch**: Bug fixes

---

## 🧪 API Testing

### Using Postman

Import Postman Collection:
```
agents_memory-API.postman_collection.json
```

### Using curl

```bash
# Health check
curl http://localhost:80/api/health

# Agent chat
curl -X POST http://localhost:80/api/agent/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Hello"}'

# Knowledge base search
curl "http://localhost:80/api/knowledge-bases/kb-123/search?q=test"
```

---

## ⚠️ Error Handling

### Standard Error Format

```json
{
  "error": {
    "code": "INVALID_REQUEST",
    "message": "Invalid request parameters",
    "details": {
      "field": "message",
      "issue": "required field is missing"
    }
  }
}
```

### HTTP Status Codes

- `200 OK` - Request successful
- `400 Bad Request` - Invalid request parameters
- `401 Unauthorized` - Unauthorized
- `403 Forbidden` - No permission
- `404 Not Found` - Resource not found
- `500 Internal Server Error` - Server error

---

## 📚 Related Documentation

- [Extension Points Documentation](extension-points.md)
- [RAGFlow Official API](https://github.com/infiniflow/ragflow)
- [Development Guide](../DEVELOPMENT.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
