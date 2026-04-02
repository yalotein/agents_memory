# Frontend Route Migration Guide

**Generated:** 2026-04-02
**Purpose:** Document legacy → canonical route migration for frontend domain normalization

## Canonical Route Mapping

### Authentication
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/login` | `/login-next` | ✅ Canonical | Use `/login-next` for all new code |
| `/logout` | `/logout` | ✅ Stable | No change needed |

### Chat/Conversation
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/chat` | `/next-chat` | ✅ Canonical | New chat interface |
| `/chats` | `/next-chats` | ✅ Canonical | Chat list |
| `/chat/share` | `/next-chats/share` | ✅ Canonical | Shared chat |

### Search
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/search` | `/next-search` | ✅ Canonical | Search interface |
| N/A | `/next-searches` | ✅ Canonical | Search list (new) |
| `/search/share` | `/next-search/share` | ✅ Canonical | Shared search |

### File Management
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/file-manager` | `/files` | ✅ Canonical | File browser |

### User Settings
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/user-setting` | `/profile-setting` | ✅ Canonical | User preferences |

### Agent
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| N/A | `/agents` | ✅ Canonical | Agent list |
| N/A | `/agent-templates` | ✅ Canonical | Agent templates |

### Knowledge Base/Dataset
| Legacy Path | Canonical Path | Status | Notes |
|-------------|----------------|--------|-------|
| `/knowledge` | `/datasets` | ⚠️ Transition | Both active during migration |
| `/dataset-overview` | `/datasets` (sub-route) | ✅ Canonical | Overview page |
| `/dataset-setting` | `/datasets` (sub-route) | ✅ Canonical | Settings page |

## Migration Rules

1. **New Features:** Always use canonical routes
2. **Bug Fixes:** Fix in both legacy and canonical if both are active
3. **Refactoring:** Only update canonical path; add redirect from legacy if needed
4. **Deprecation:** Mark legacy routes with `@deprecated` comments

## HTTP Client Rules

Per `web/AGENTS.md`:
- New request code → use `web/src/utils/next-request.ts`
- Legacy paths may use `web/src/utils/request.ts`
- Goal: Phase out `request.ts` in favor of `next-request.ts`

## Component Duplication Warning

Per `web/AGENTS.md` ANTI-PATTERNS:
- Do not add a third duplicated component variant when legacy/new pair exists
- Verify which path you're editing before making changes

## Service Layer Consolidation Status

### Services with Legacy/Canonical Pairs

| Legacy Service | Canonical Service | Status | Notes |
|-----------------|-------------------|--------|-------|
| `chat-service.ts` | `next-chat-service.ts` | ✅ Identified | Legacy uses `@/utils/request`, canonical uses `next-*` utilities |
| `search-service.ts` | ? | ⚠️ Pending | Need to verify canonical search service |

### Hooks Consolidation Status

Current hooks按功能域分离，无重复：
- **Auth**: `auth-hooks.ts`, `login-hooks.ts`
- **Chat**: `chat-hooks.ts`, `use-chat-request.ts`
- **Chunk**: `chunk-hooks.ts`, `use-chunk-request.ts`
- **Document**: `document-hooks.ts`, `use-document-request.ts`
- **File**: `file-manager-hooks.ts`, `use-file-request.ts`
- **Knowledge**: `knowledge-hooks.ts`, `use-knowledge-request.ts`
- **Agent**: `use-agent-request.ts`
- **LLM**: `llm-hooks.tsx`, `use-llm-request.ts`
- **MCP**: `use-mcp-request.ts`

**Status:** 按功能域分离是合理的，每个 domain 有一个 canonical hook，符合计划要求。


## HTTP Client Migration Status

### Current State (2026-04-02)

**Legacy Request Imports:** 19 files still use `@/utils/request`

Services:
- `admin-service.ts`
- `agent-service.ts`
- `chat-service.ts` (legacy)
- `file-manager-service.ts`
- `flow-service.ts`
- `knowledge-service.ts`
- `mcp-server-service.ts`
- `plugin-service.ts`
- `search-service.ts`
- `user-service.ts`

Hooks:
- `document-hooks.ts`

Components (document-preview):
- `dataflow-result/components/document-preview/*.tsx` (5 files)
- `chunk/parsed-result/.../document-preview/*.tsx` (3 files)

### Canonical HTTP Client

**File:** `web/src/utils/next-request.ts`
**Features:**
- Uses axios
- Internationalized error messages (i18n)
- Better error handling
- Type-safe ResultCode enum

### Migration Plan

1. **Priority 1:** Migrate `chat-service.ts` → use `next-chat-service.ts` pattern
2. **Priority 2:** Migrate remaining services
3. **Priority 3:** Migrate hooks
4. **Priority 4:** Migrate document-preview components


## Component Duplication Analysis

### ChunkCard Components (3 Duplicates Found)

| Location | Path |
|----------|------|
| dataflow-result | `./components/chunk-card/` |
| add-knowledge | `./components/knowledge-chunk/components/chunk-card/` |
| chunk | `./chunk-card.tsx` (or similar) |

### DocumentPreview Components (3+ Duplicates Found)

| Location | Path |
|----------|------|
| dataflow-result | `./components/document-preview/` |
| chunk/parsed-result/add-knowledge | `./components/knowledge-chunk/components/document-preview/` |
| next-search | `./document-preview-modal/` (modal variant) |

### Recommended Action

Create shared components:
1. **`web/src/components/chunk-card/`** - Unified ChunkCard component
2. **`web/src/components/document-preview/`** - Unified DocumentPreview component

**Implementation Notes:**
- Move shared logic to `web/src/lib/chunk-utils.ts` if applicable
- Keep component props flexible to accommodate different use cases
- Add storybook or examples for documentation
- Update all 6+ locations to use shared components

**Estimated Effort:** 4-6 hours (needs careful testing of each page)

