# Dependency Baseline Report
**Generated:** 2026-04-02
**Purpose:** Document current cross-module dependencies as baseline for Task 4 refactoring

## Current State Summary

| Module | Imports Others | Is Imported By | Net Status |
|--------|----------------|----------------|------------|
| `api/` | rag, agent, deepdoc | rag, agent, deepdoc | 🔴 **Cyclic dependency** |
| `rag/` | api | api | 🔴 **Reverse dependency** |
| `agent/` | api | api | 🔴 **Reverse dependency** |
| `deepdoc/` | api | api | 🔴 **Reverse dependency** |

## Reverse Dependency Violations (to be fixed in Task 4)

### rag/ → api/ (~60 violations)

**Common imports from `api`:**
- `api.utils.api_utils.timeout`
- `api.utils.file_utils.get_project_base_directory`
- `api.db.services.llm_service.LLMBundle`
- `api.db.services.task_service.TaskService`
- `api.db.services.knowledgebase_service.KnowledgebaseService`
- `api.db.services.document_service.DocumentService`
- `api.db.LLMType`

**Key files:**
- `rag/svr/task_executor.py` - 15+ imports from api/
- `rag/flow/` - 20+ imports from api/
- `rag/app/` - 10+ imports from api/
- `rag/utils/` - 8+ imports from api/

### agent/ → api/ (~30 violations)

**Common imports from `api`:**
- `api.utils.api_utils.timeout` (17 files)
- `api.db.services.llm_service.LLMBundle`
- `api.db.services.tenant_llm_service.TenantLLMService`
- `api.db.services.mcp_server_service.MCPServerService`
- `api.db.services.document_service.DocumentService`
- `api.db.services.dialog_service.meta_filter`
- `api.db.services.knowledgebase_service.KnowledgebaseService`
- `api.db.LLMType`
- `api.utils.get_uuid`, `api.utils.hash_str2int`

**Key files:**
- `agent/component/` - 10 files with timeout + LLM imports
- `agent/tools/` - 12 files with timeout imports
- `agent/canvas.py` - FileService, get_uuid imports

### deepdoc/ → api/ (~8 violations)

**Common imports from `api`:**
- `api.utils.file_utils.get_project_base_directory` (5 files)
- `api.utils.common.pip_install_torch` (2 files)
- `api.db.services.llm_service.LLMBundle` (2 files)
- `api.db.LLMType`
- `api.utils.api_utils.timeout`

**Key files:**
- `deepdoc/vision/` - 4 files with get_project_base_directory
- `deepdoc/parser/` - 3 files with api imports

## Target Dependency Hierarchy

```
                ┌─────────┐
                │  api/   │  ← HTTP layer (top)
                └────┬────┘
                     │ ✅ allowed
                ┌────▼────┐
                │ agent/  │  ← Workflow layer
                └────┬────┘
                     │ ✅ allowed
                ┌────▼────┐
                │  rag/   │  ← Core layer
                └────┬────┘
                     │ ✅ allowed
                ┌────▼────┐
                │ deepdoc/│  ← Parser layer (bottom)
                └─────────┘

                ┌─────────┐
                │  infra/ │  ← Shared utilities (anyone can use)
                └─────────┘
```

## Refactoring Plan (Task 4)

### Move to infra/ (no upstream dependencies):
- `api.utils.api_utils.timeout` → `infra/timing.py`
- `api.utils.file_utils.get_project_base_directory` → `infra/paths.py`
- `api.utils.api_utils.get_uuid` → `infra/ids.py`
- `api.utils.hash_str2int` → `infra/hashes.py`
- `api.utils.base64_image` → `infra/images.py`

### Move to neutral core/:
- `api.db.LLMType` → `core/enums.py`
- `api.db.ParserType` → `core/enums.py`

### Refactor service dependencies:
- Consider dependency injection for `LLMBundle`
- Move service interfaces to core/ where appropriate

## Notes

- This baseline was generated using `grep -r "^from api\."` across modules
- Total violations: ~98 reverse dependencies
- Estimated effort for Task 4: 2-3 days
