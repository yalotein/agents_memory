# 技术实现指南 - Knowledge Base Enhancement

## 1. 前端状态管理方案

### 使用 Zustand 进行全局状态管理

```typescript
// stores/useKnowledgeBaseStore.ts
import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface KnowledgeBase {
  id: string
  name: string
  description: string
  documentCount: number
  color?: string
  tags?: string[]
}

interface KnowledgeBaseState {
  knowledgeBases: KnowledgeBase[]
  selectedKBIds: string[]
  isLoading: boolean

  // Actions
  setKnowledgeBases: (kbs: KnowledgeBase[]) => void
  addKnowledgeBase: (kb: KnowledgeBase) => void
  updateKnowledgeBase: (id: string, data: Partial<KnowledgeBase>) => void
  deleteKnowledgeBase: (id: string) => void
  setSelectedKBs: (ids: string[]) => void
  toggleKB: (id: string) => void
  clearSelection: () => void
}

export const useKnowledgeBaseStore = create<KnowledgeBaseState>()(
  persist(
    (set, get) => ({
      knowledgeBases: [],
      selectedKBIds: [],
      isLoading: false,

      setKnowledgeBases: (kbs) => set({ knowledgeBases: kbs }),

      addKnowledgeBase: (kb) => set((state) => ({
        knowledgeBases: [...state.knowledgeBases, kb]
      })),

      updateKnowledgeBase: (id, data) => set((state) => ({
        knowledgeBases: state.knowledgeBases.map((kb) =>
          kb.id === id ? { ...kb, ...data } : kb
        )
      })),

      deleteKnowledgeBase: (id) => set((state) => ({
        knowledgeBases: state.knowledgeBases.filter((kb) => kb.id !== id),
        selectedKBIds: state.selectedKBIds.filter((kbId) => kbId !== id)
      })),

      setSelectedKBs: (ids) => set({ selectedKBIds: ids }),

      toggleKB: (id) => set((state) => ({
        selectedKBIds: state.selectedKBIds.includes(id)
          ? state.selectedKBIds.filter((kbId) => kbId !== id)
          : [...state.selectedKBIds, id]
      })),

      clearSelection: () => set({ selectedKBIds: [] }),
    }),
    {
      name: 'knowledge-base-storage',
      partialize: (state) => ({ selectedKBIds: state.selectedKBIds }),
    }
  )
)
```

```typescript
// stores/useTagStore.ts
import { create } from 'zustand'

interface Tag {
  id: string
  name: string
  color: string
  parentId?: string
  documentCount: number
}

interface TagState {
  tags: Tag[]
  selectedTags: string[]
  isLoading: boolean

  // Actions
  setTags: (tags: Tag[]) => void
  addTag: (tag: Tag) => void
  updateTag: (id: string, data: Partial<Tag>) => void
  deleteTag: (id: string) => void
  setSelectedTags: (ids: string[]) => void
  toggleTag: (id: string) => void
  getTagById: (id: string) => Tag | undefined
  getChildTags: (parentId: string) => Tag[]
}

export const useTagStore = create<TagState>()((set, get) => ({
  tags: [],
  selectedTags: [],
  isLoading: false,

  setTags: (tags) => set({ tags }),

  addTag: (tag) => set((state) => ({
    tags: [...state.tags, tag]
  })),

  updateTag: (id, data) => set((state) => ({
    tags: state.tags.map((tag) =>
      tag.id === id ? { ...tag, ...data } : tag
    )
  })),

  deleteTag: (id) => set((state) => ({
    tags: state.tags.filter((tag) => tag.id !== id),
    selectedTags: state.selectedTags.filter((tagId) => tagId !== id)
  })),

  setSelectedTags: (ids) => set({ selectedTags: ids }),

  toggleTag: (id) => set((state) => ({
    selectedTags: state.selectedTags.includes(id)
      ? state.selectedTags.filter((tagId) => tagId !== id)
      : [...state.selectedTags, id]
  })),

  getTagById: (id) => get().tags.find((tag) => tag.id === id),

  getChildTags: (parentId) => get().tags.filter((tag) => tag.parentId === parentId),
}))
```

```typescript
// stores/useDocumentStore.ts
import { create } from 'zustand'

interface Document {
  id: string
  name: string
  type: string
  size: string
  uploadedAt: string
  status: 'processing' | 'ready' | 'error'
  knowledgeBaseIds: string[]
  tags: string[]
}

interface DocumentState {
  documents: Document[]
  selectedDocuments: string[]
  isLoading: boolean

  // Actions
  setDocuments: (docs: Document[]) => void
  addDocument: (doc: Document) => void
  updateDocument: (id: string, data: Partial<Document>) => void
  deleteDocuments: (ids: string[]) => void
  setSelectedDocuments: (ids: string[]) => void
  toggleDocument: (id: string) => void
  addTagsToDocuments: (docIds: string[], tagIds: string[]) => void
  removeTagsFromDocuments: (docIds: string[], tagIds: string[]) => void
}

export const useDocumentStore = create<DocumentState>()((set, get) => ({
  documents: [],
  selectedDocuments: [],
  isLoading: false,

  setDocuments: (docs) => set({ documents: docs }),

  addDocument: (doc) => set((state) => ({
    documents: [...state.documents, doc]
  })),

  updateDocument: (id, data) => set((state) => ({
    documents: state.documents.map((doc) =>
      doc.id === id ? { ...doc, ...data } : doc
    )
  })),

  deleteDocuments: (ids) => set((state) => ({
    documents: state.documents.filter((doc) => !ids.includes(doc.id)),
    selectedDocuments: state.selectedDocuments.filter((id) => !ids.includes(id))
  })),

  setSelectedDocuments: (ids) => set({ selectedDocuments: ids }),

  toggleDocument: (id) => set((state) => ({
    selectedDocuments: state.selectedDocuments.includes(id)
      ? state.selectedDocuments.filter((docId) => docId !== id)
      : [...state.selectedDocuments, id]
  })),

  addTagsToDocuments: (docIds, tagIds) => set((state) => ({
    documents: state.documents.map((doc) =>
      docIds.includes(doc.id)
        ? { ...doc, tags: [...new Set([...doc.tags, ...tagIds])] }
        : doc
    )
  })),

  removeTagsFromDocuments: (docIds, tagIds) => set((state) => ({
    documents: state.documents.map((doc) =>
      docIds.includes(doc.id)
        ? { ...doc, tags: doc.tags.filter((tagId) => !tagIds.includes(tagId)) }
        : doc
    )
  })),
}))
```

---

## 2. API集成层设计

### 使用 React Query 进行数据获取和缓存

```typescript
// lib/api/client.ts
import axios from 'axios'

const apiClient = axios.create({
  // Vue/Vite 迁移后建议使用 `VITE_API_URL`（例如 "/v1" 或 "http://127.0.0.1:9380/v1"）
  baseURL: process.env.VITE_API_URL || '/v1',
  headers: {
    'Content-Type': 'application/json',
  },
})

// Request interceptor for adding auth token
apiClient.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => Promise.reject(error)
)

// Response interceptor for error handling
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // Handle unauthorized
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

export default apiClient
```

```typescript
// hooks/useKnowledgeBases.ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import apiClient from '@/lib/api/client'
import { KnowledgeBase } from '@/types'

// Fetch all knowledge bases
export function useKnowledgeBases() {
  return useQuery({
    queryKey: ['knowledgeBases'],
    queryFn: async () => {
      const { data } = await apiClient.get<KnowledgeBase[]>('/knowledge-bases')
      return data
    },
  })
}

// Fetch single knowledge base
export function useKnowledgeBase(id: string) {
  return useQuery({
    queryKey: ['knowledgeBase', id],
    queryFn: async () => {
      const { data } = await apiClient.get<KnowledgeBase>(`/knowledge-bases/${id}`)
      return data
    },
    enabled: !!id,
  })
}

// Create knowledge base
export function useCreateKnowledgeBase() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (kb: Omit<KnowledgeBase, 'id'>) => {
      const { data } = await apiClient.post('/knowledge-bases', kb)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['knowledgeBases'] })
    },
  })
}

// Update knowledge base
export function useUpdateKnowledgeBase() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, ...data }: Partial<KnowledgeBase> & { id: string }) => {
      const { data: result } = await apiClient.put(`/knowledge-bases/${id}`, data)
      return result
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ['knowledgeBases'] })
      queryClient.invalidateQueries({ queryKey: ['knowledgeBase', variables.id] })
    },
  })
}

// Delete knowledge base
export function useDeleteKnowledgeBase() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (id: string) => {
      await apiClient.delete(`/knowledge-bases/${id}`)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['knowledgeBases'] })
    },
  })
}
```

```typescript
// hooks/useTags.ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import apiClient from '@/lib/api/client'
import { Tag } from '@/types'

export function useTags() {
  return useQuery({
    queryKey: ['tags'],
    queryFn: async () => {
      const { data } = await apiClient.get<Tag[]>('/tags')
      return data
    },
  })
}

export function useCreateTag() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (tag: Omit<Tag, 'id' | 'documentCount'>) => {
      const { data } = await apiClient.post('/tags', tag)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tags'] })
    },
  })
}

export function useUpdateTag() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, ...data }: Partial<Tag> & { id: string }) => {
      const { data: result } = await apiClient.put(`/tags/${id}`, data)
      return result
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tags'] })
    },
  })
}

export function useDeleteTag() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (id: string) => {
      await apiClient.delete(`/tags/${id}`)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tags'] })
    },
  })
}
```

```typescript
// hooks/useDocuments.ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import apiClient from '@/lib/api/client'
import { Document, SearchFilters } from '@/types'

export function useDocuments(filters?: SearchFilters) {
  return useQuery({
    queryKey: ['documents', filters],
    queryFn: async () => {
      const { data } = await apiClient.get<Document[]>('/documents', {
        params: filters,
      })
      return data
    },
  })
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: ['document', id],
    queryFn: async () => {
      const { data } = await apiClient.get<Document>(`/documents/${id}`)
      return data
    },
    enabled: !!id,
  })
}

export function useUploadDocument() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (formData: FormData) => {
      const { data } = await apiClient.post('/documents/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })
}

export function useUpdateDocument() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, ...data }: Partial<Document> & { id: string }) => {
      const { data: result } = await apiClient.put(`/documents/${id}`, data)
      return result
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['document', variables.id] })
    },
  })
}

export function useDeleteDocuments() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (ids: string[]) => {
      await apiClient.delete('/documents', { data: { ids } })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })
}

export function useAddTagsToDocuments() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ documentIds, tagIds }: { documentIds: string[]; tagIds: string[] }) => {
      const { data } = await apiClient.post('/documents/tags', {
        document_ids: documentIds,
        tag_ids: tagIds,
      })
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })
}

export function useRemoveTagsFromDocuments() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ documentIds, tagIds }: { documentIds: string[]; tagIds: string[] }) => {
      await apiClient.delete('/documents/tags', {
        data: {
          document_ids: documentIds,
          tag_ids: tagIds,
        },
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })
}
```

---

## 3. 多知识库对话功能

```typescript
// hooks/useChat.ts
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import apiClient from '@/lib/api/client'
import { Message, ChatConfig } from '@/types'

export function useSendMessage(chatId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({
      message,
      configId
    }: {
      message: string
      configId?: string
    }) => {
      const { data } = await apiClient.post<Message>(`/chat/${chatId}/message`, {
        message,
        config_id: configId,
      })
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['messages', chatId] })
    },
  })
}

export function useCreateConfiguredChat() {
  return useMutation({
    mutationFn: async (config: {
      knowledgeBaseIds: string[]
      documentIds?: string[]
      tagIds?: string[]
      name?: string
    }) => {
      const { data } = await apiClient.post('/chat/configured', config)
      return data
    },
  })
}

export function useUpdateChatConfig() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({
      configId,
      ...config
    }: Partial<ChatConfig> & { configId: string }) => {
      const { data } = await apiClient.put(`/chat/config/${configId}`, config)
      return data
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ['chatConfig', variables.configId] })
    },
  })
}
```

---

## 4. 性能优化建议

### 4.1 虚拟滚动

```typescript
// components/documents/virtualized-document-list.tsx
import { useVirtualizer } from '@tanstack/react-virtual'
import { useRef } from 'react'

export function VirtualizedDocumentList({ documents }: { documents: Document[] }) {
  const parentRef = useRef<HTMLDivElement>(null)

  const virtualizer = useVirtualizer({
    count: documents.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 80, // Estimated height of each item
    overscan: 5,
  })

  return (
    <div ref={parentRef} className="h-full overflow-auto">
      <div
        style={{
          height: `${virtualizer.getTotalSize()}px`,
          position: 'relative',
        }}
      >
        {virtualizer.getVirtualItems().map((virtualItem) => {
          const document = documents[virtualItem.index]
          return (
            <div
              key={virtualItem.key}
              style={{
                position: 'absolute',
                top: 0,
                left: 0,
                width: '100%',
                height: `${virtualItem.size}px`,
                transform: `translateY(${virtualItem.start}px)`,
              }}
            >
              <DocumentItem document={document} />
            </div>
          )
        })}
      </div>
    </div>
  )
}
```

### 4.2 搜索防抖

```typescript
// hooks/useDebounce.ts
import { useEffect, useState } from 'react'

export function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState<T>(value)

  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedValue(value)
    }, delay)

    return () => {
      clearTimeout(handler)
    }
  }, [value, delay])

  return debouncedValue
}

// Usage in search
function SearchComponent() {
  const [searchQuery, setSearchQuery] = useState('')
  const debouncedQuery = useDebounce(searchQuery, 300)

  const { data } = useDocuments({ keyword: debouncedQuery })

  return (
    <Input
      value={searchQuery}
      onChange={(e) => setSearchQuery(e.target.value)}
      placeholder="Search..."
    />
  )
}
```

### 4.3 图片懒加载

```typescript
// components/ui/lazy-image.tsx
import { useState, useEffect, useRef } from 'react'

export function LazyImage({ src, alt, ...props }: React.ImgHTMLAttributes<HTMLImageElement>) {
  const [isLoaded, setIsLoaded] = useState(false)
  const imgRef = useRef<HTMLImageElement>(null)

  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setIsLoaded(true)
          observer.disconnect()
        }
      },
      { rootMargin: '100px' }
    )

    if (imgRef.current) {
      observer.observe(imgRef.current)
    }

    return () => observer.disconnect()
  }, [])

  return (
    <img
      ref={imgRef}
      src={isLoaded ? src : undefined}
      alt={alt}
      {...props}
    />
  )
}
```

---

## 5. 后端API规范

### RESTful API设计

```python
# FastAPI Example

from fastapi import FastAPI, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional

app = FastAPI()

# Models
class TagCreate(BaseModel):
    name: str
    color: str
    parent_id: Optional[str] = None
    description: Optional[str] = None

class Tag(TagCreate):
    id: str
    document_count: int

class DocumentBase(BaseModel):
    name: str
    knowledge_base_ids: List[str]
    tag_ids: List[str]

class Document(DocumentBase):
    id: str
    size: str
    type: str
    uploaded_at: str
    status: str

# Endpoints
@app.get("/api/tags", response_model=List[Tag])
async def get_tags():
    """Get all tags"""
    pass

@app.post("/api/tags", response_model=Tag)
async def create_tag(tag: TagCreate):
    """Create a new tag"""
    pass

@app.put("/api/tags/{tag_id}", response_model=Tag)
async def update_tag(tag_id: str, tag: TagCreate):
    """Update a tag"""
    pass

@app.delete("/api/tags/{tag_id}")
async def delete_tag(tag_id: str):
    """Delete a tag"""
    pass

@app.get("/api/documents", response_model=List[Document])
async def get_documents(
    knowledge_base_ids: Optional[List[str]] = None,
    tag_ids: Optional[List[str]] = None,
    file_types: Optional[List[str]] = None,
    status: Optional[List[str]] = None,
    sort_by: str = "date",
    sort_order: str = "desc",
):
    """Get filtered documents"""
    pass

@app.post("/api/documents/tags")
async def add_tags_to_documents(
    document_ids: List[str],
    tag_ids: List[str],
):
    """Add tags to multiple documents"""
    pass

@app.post("/api/chat/configured")
async def create_configured_chat(
    knowledge_base_ids: List[str],
    document_ids: Optional[List[str]] = None,
    tag_ids: Optional[List[str]] = None,
    name: Optional[str] = None,
):
    """Create a chat with specific knowledge sources"""
    pass

@app.post("/api/chat/{chat_id}/message")
async def send_message(
    chat_id: str,
    message: str,
    config_id: Optional[str] = None,
):
    """Send a message in a chat with optional config"""
    pass
```

---

## 6. 数据库Schema设计

```sql
-- Knowledge Bases Table
CREATE TABLE knowledge_bases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    description TEXT,
    color VARCHAR(7),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Tags Table
CREATE TABLE tags (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL UNIQUE,
    color VARCHAR(7) NOT NULL,
    parent_id UUID REFERENCES tags(id) ON DELETE CASCADE,
    description TEXT,
    is_global BOOLEAN DEFAULT false,
    knowledge_base_id UUID REFERENCES knowledge_bases(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Documents Table
CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    file_path TEXT NOT NULL,
    file_type VARCHAR(50) NOT NULL,
    file_size BIGINT NOT NULL,
    status VARCHAR(20) DEFAULT 'processing',
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP,
    metadata JSONB
);

-- Document-KnowledgeBase Junction Table
CREATE TABLE document_knowledge_bases (
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    knowledge_base_id UUID REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id, knowledge_base_id)
);

-- Document-Tag Junction Table
CREATE TABLE document_tags (
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    tag_id UUID REFERENCES tags(id) ON DELETE CASCADE,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id, tag_id)
);

-- Chat Configurations Table
CREATE TABLE chat_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chat_id UUID NOT NULL,
    name VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Chat Config - Knowledge Base Junction
CREATE TABLE chat_config_knowledge_bases (
    config_id UUID REFERENCES chat_configs(id) ON DELETE CASCADE,
    knowledge_base_id UUID REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    PRIMARY KEY (config_id, knowledge_base_id)
);

-- Chat Config - Document Junction
CREATE TABLE chat_config_documents (
    config_id UUID REFERENCES chat_configs(id) ON DELETE CASCADE,
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    PRIMARY KEY (config_id, document_id)
);

-- Chat Config - Tag Junction
CREATE TABLE chat_config_tags (
    config_id UUID REFERENCES chat_configs(id) ON DELETE CASCADE,
    tag_id UUID REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (config_id, tag_id)
);

-- Indexes
CREATE INDEX idx_documents_status ON documents(status);
CREATE INDEX idx_documents_file_type ON documents(file_type);
CREATE INDEX idx_documents_uploaded_at ON documents(uploaded_at);
CREATE INDEX idx_tags_parent_id ON tags(parent_id);
CREATE INDEX idx_document_tags_document_id ON document_tags(document_id);
CREATE INDEX idx_document_tags_tag_id ON document_tags(tag_id);

-- View for document count per tag
CREATE VIEW tag_document_counts AS
SELECT
    t.id as tag_id,
    t.name,
    COUNT(dt.document_id) as document_count
FROM tags t
LEFT JOIN document_tags dt ON t.id = dt.tag_id
GROUP BY t.id, t.name;

-- View for document count per knowledge base
CREATE VIEW kb_document_counts AS
SELECT
    kb.id as kb_id,
    kb.name,
    COUNT(dkb.document_id) as document_count
FROM knowledge_bases kb
LEFT JOIN document_knowledge_bases dkb ON kb.id = dkb.knowledge_base_id
GROUP BY kb.id, kb.name;
```

---

## 7. 下一步行动

### 立即可以开始的任务:

1. **安装依赖**
```bash
cd frontend
pnpm add zustand @tanstack/react-query @tanstack/react-virtual
```

2. **创建类型定义文件**
```typescript
// types/index.ts
export interface KnowledgeBase {
  id: string
  name: string
  description: string
  documentCount: number
  color?: string
  tags?: string[]
}

export interface Tag {
  id: string
  name: string
  color: string
  parentId?: string
  description?: string
  documentCount: number
  isGlobal?: boolean
}

export interface Document {
  id: string
  name: string
  size: string
  type: string
  uploadedAt: string
  status: 'processing' | 'ready' | 'error'
  knowledgeBaseIds: string[]
  tags: Tag[]
}

export interface SearchFilters {
  keyword?: string
  knowledgeBases: string[]
  tags: string[]
  fileTypes: string[]
  dateRange?: 'today' | 'week' | 'month' | 'all'
  status?: ('processing' | 'ready' | 'error')[]
  sortBy: 'name' | 'date' | 'size' | 'relevance'
  sortOrder: 'asc' | 'desc'
}
```

3. **设置 React Query Provider**
```typescript
// app/providers.tsx
"use client"

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ReactQueryDevtools } from '@tanstack/react-query-devtools'
import { useState } from 'react'

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60 * 1000,
            gcTime: 5 * 60 * 1000,
          },
        },
      })
  )

  return (
    <QueryClientProvider client={queryClient}>
      {children}
      <ReactQueryDevtools initialIsOpen={false} />
    </QueryClientProvider>
  )
}
```

4. **开始集成组件到现有页面**

祝开发顺利！有任何问题随时联系。

---

**Documentation Metadata**
- **Owner:** @rebeccaz4
- **Last Verified:** 2026-04-02
- **Status:** Active
- **Original Location:** `knowledge/doc/IMPLEMENTATION_GUIDE.md`
