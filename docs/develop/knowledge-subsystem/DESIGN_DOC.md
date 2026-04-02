# 知识库系统功能增强设计文档

## 1. Paperless-ngx 研究分析

### 1.1 Paperless 核心特性
- **前端技术栈**: Angular + TypeScript
- **文档管理**: 强大的标签系统、自定义字段、文档链接
- **搜索系统**: 支持按标签、类型、自定义字段过滤
- **文档关联**: 通过自定义字段实现文档间链接

### 1.2 可借鉴的设计模式

#### 标签系统
- 多标签支持(一个文档可有多个标签)
- 标签颜色标识
- 标签层级结构
- 批量标签操作

#### 自定义字段
- 灵活的元数据系统
- 支持多种数据类型(文本、数字、日期、链接等)
- 可用于文档间引用

#### 搜索过滤
- 多条件组合搜索
- 保存的视图(Saved Views)
- 实时搜索建议

---

## 2. 多知识库集成对话系统设计

### 2.1 需求分析
当前系统:
- 每个知识库(Knowledge Base)独立对话
- 无法跨知识库检索
- 缺乏灵活的知识源选择

目标系统:
- 支持选择多个知识库进行对话
- 动态切换知识源
- 支持单文件级别的精确检索
- Workspace本质上也是标签系统

### 2.2 数据模型设计

```typescript
// 知识库模型(扩展)
interface KnowledgeBase {
  id: string
  name: string
  description: string
  color?: string           // 颜色标识
  icon?: string            // 图标
  tags: string[]           // 关联标签
  documentCount: number
  createdAt: string
  updatedAt: string
  isActive?: boolean       // 是否在当前会话中激活
}

// 文档模型(扩展)
interface Document {
  id: string
  name: string
  size: string
  type: 'pdf' | 'docx' | 'txt' | 'md' | 'xlsx' | 'pptx'
  uploadedAt: string
  status: 'processing' | 'ready' | 'error'
  knowledgeBaseIds: string[]  // 可属于多个知识库
  tags: Tag[]                  // 标签数组
  customFields?: CustomField[] // 自定义字段
  linkedDocuments?: string[]   // 关联文档ID
  metadata?: {
    author?: string
    createdDate?: string
    modifiedDate?: string
    pageCount?: number
    wordCount?: number
  }
}

// 标签模型
interface Tag {
  id: string
  name: string
  color: string
  parentId?: string          // 支持层级结构
  description?: string
  documentCount: number
}

// 自定义字段
interface CustomField {
  id: string
  name: string
  type: 'text' | 'number' | 'date' | 'link' | 'select' | 'multiselect'
  value: any
}

// 对话配置(新增)
interface ChatConfig {
  id: string
  chatId: string
  selectedKnowledgeBases: string[]  // 多个知识库
  selectedDocuments?: string[]       // 特定文档
  selectedTags?: string[]            // 按标签筛选
  searchScope: 'all' | 'knowledge-bases' | 'documents' | 'tags'
  createdAt: string
}

// 消息模型(扩展)
interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: string
  sources?: {
    documentId: string
    documentName: string
    knowledgeBaseName: string    // 显示来源知识库
    knowledgeBaseId: string
    relevance: number
    excerpt?: string              // 引用片段
    page?: number                 // PDF页码
  }[]
  chatConfigId?: string           // 关联的对话配置
}
```

### 2.3 UI组件设计

#### 2.3.1 知识源选择器组件 (KnowledgeSourceSelector)

位置: 对话页面顶部或侧边栏

功能:
- 多选知识库(复选框)
- 快速切换模式(全部/当前/自定义)
- 显示已选数量
- 支持搜索和过滤

```typescript
// components/chat/knowledge-source-selector.tsx
interface KnowledgeSourceSelectorProps {
  selectedKBs: string[]
  availableKBs: KnowledgeBase[]
  onSelectionChange: (kbIds: string[]) => void
  mode: 'all' | 'single' | 'multiple'
}
```

设计建议:
```
┌─────────────────────────────────────────┐
│ 知识源选择 (3个已选)              [全选] │
├─────────────────────────────────────────┤
│ 🔍 搜索知识库...                        │
├─────────────────────────────────────────┤
│ ☑ Product Documentation      24 docs    │
│ ☑ Technical Guides           18 docs    │
│ ☐ FAQ Database              42 docs    │
│ ☑ Internal Wiki             156 docs    │
│                                          │
│ [高级选项 ▼]                             │
│   ○ 按标签筛选                           │
│   ○ 按文件类型                           │
│   ○ 选择特定文档                         │
└─────────────────────────────────────────┘
```

#### 2.3.2 高级检索面板 (AdvancedSearchPanel)

```typescript
// components/chat/advanced-search-panel.tsx
interface AdvancedSearchPanelProps {
  onFilterChange: (filters: SearchFilters) => void
  availableTags: Tag[]
  availableKBs: KnowledgeBase[]
}

interface SearchFilters {
  knowledgeBases: string[]
  tags: string[]
  fileTypes: string[]
  dateRange?: { from: Date; to: Date }
  customFields?: Record<string, any>
  specificDocuments?: string[]
}
```

设计建议:
```
┌─────────────────────────────────────────┐
│ 高级检索                                 │
├─────────────────────────────────────────┤
│ 知识库: [Product Docs] [Tech Guides]    │
│                                          │
│ 标签: [API] [Guide] [+添加]             │
│                                          │
│ 文件类型: ☑PDF ☑MD ☐DOCX ☐TXT          │
│                                          │
│ 时间范围: [最近7天 ▼]                    │
│                                          │
│ 特定文档:                                │
│  • API Documentation.pdf      [×]       │
│  • Quick Start Guide.md       [×]       │
│  [+ 添加文档]                            │
│                                          │
│ [重置] [应用过滤器]                      │
└─────────────────────────────────────────┘
```

#### 2.3.3 对话区域增强 (ChatArea Enhancement)

在消息来源显示中增加知识库信息:

```typescript
// 消息来源显示
<div className="sources">
  <h4>引用来源 (3个)</h4>
  {message.sources.map(source => (
    <SourceCard
      key={source.documentId}
      documentName={source.documentName}
      knowledgeBase={source.knowledgeBaseName}  // 新增
      relevance={source.relevance}
      excerpt={source.excerpt}                  // 新增
      page={source.page}                        // 新增
      onClick={() => viewDocument(source.documentId)}
    />
  ))}
</div>
```

### 2.4 API接口设计

```typescript
// API接口
interface ChatAPI {
  // 创建配置化对话
  createConfiguredChat(config: {
    knowledgeBaseIds: string[]
    documentIds?: string[]
    tagIds?: string[]
    name?: string
  }): Promise<{ chatId: string; configId: string }>

  // 发送消息(带配置)
  sendMessage(params: {
    chatId: string
    message: string
    configId?: string  // 使用特定配置
  }): Promise<Message>

  // 更新对话配置
  updateChatConfig(configId: string, config: Partial<ChatConfig>): Promise<void>

  // 搜索文档(跨知识库)
  searchDocuments(filters: SearchFilters): Promise<Document[]>
}
```

---

## 3. 标签系统设计

### 3.1 标签管理功能

#### 3.1.1 标签数据结构

```typescript
interface Tag {
  id: string
  name: string
  color: string              // 十六进制颜色
  description?: string
  parentId?: string          // 父标签ID(支持层级)
  knowledgeBaseId?: string   // 可选:属于特定知识库
  isGlobal: boolean          // 是否全局标签
  documentCount: number
  createdAt: string
  updatedAt: string
}

// 标签层级示例:
// - 技术栈 (parent)
//   - 前端 (child)
//     - React (grandchild)
//     - Vue (grandchild)
//   - 后端 (child)
//     - Node.js (grandchild)
```

#### 3.1.2 标签管理界面

新增页面: `/dashboard/tags`

功能:
- 创建/编辑/删除标签
- 层级管理(拖拽排序)
- 颜色选择
- 查看标签下的所有文档
- 批量标签操作

组件:
```typescript
// components/tags/tag-manager.tsx
// components/tags/tag-tree.tsx (层级显示)
// components/tags/tag-editor.tsx (编辑对话框)
// components/tags/tag-selector.tsx (多选标签)
```

UI设计:
```
┌─────────────────────────────────────────────────────────┐
│ 标签管理                                    [+ 新建标签] │
├──────────────────┬──────────────────────────────────────┤
│ 标签树           │  标签详情: "API"                      │
│                  │  ─────────────────────────────────    │
│ 📁 技术栈 (124)  │  名称: API                            │
│   📄 前端 (45)   │  颜色: 🔵 蓝色                        │
│     • React (20) │  描述: API相关文档                    │
│     • Vue (15)   │  所属: 全局标签                       │
│     • Angular(10)│  文档数: 42                           │
│   📄 后端 (79)   │                                       │
│ 📁 项目 (86)     │  关联文档 (42):                       │
│ 📁 文档类型 (200)│  • API Documentation.pdf              │
│   • Guide (120)  │  • REST API Guide.md                  │
│   • API (42)     │  • Authentication.docx                │
│   • Tutorial(38) │  ...                                  │
│                  │                                       │
│ [全部展开]       │  [编辑] [删除] [查看所有文档]         │
└──────────────────┴──────────────────────────────────────┘
```

### 3.2 文档标签功能

#### 3.2.1 为文档添加标签

位置:
1. 文档上传时选择标签
2. 文档列表批量添加
3. 文档详情页编辑标签

组件:
```typescript
// components/documents/document-tags.tsx
interface DocumentTagsProps {
  documentId: string
  currentTags: Tag[]
  availableTags: Tag[]
  onTagsChange: (tags: string[]) => void
  mode: 'view' | 'edit'
}
```

UI示例:
```
文档标签: [API] [Guide] [v2.0] [+ 添加标签]

// 编辑模式
┌───────────────────────────┐
│ 🔍 搜索或创建标签...      │
├───────────────────────────┤
│ 建议标签:                 │
│ • API                     │
│ • Documentation           │
│ • Guide                   │
│                           │
│ 最近使用:                 │
│ • Tutorial                │
│ • Frontend                │
│                           │
│ [+ 创建新标签]            │
└───────────────────────────┘
```

#### 3.2.2 批量标签操作

在文档列表页添加:
```
☑ 已选择 15 个文档
[添加标签] [移除标签] [替换标签]
```

### 3.3 标签搜索和过滤

#### 在所有列表页面添加标签过滤器

```typescript
// components/filters/tag-filter.tsx
interface TagFilterProps {
  selectedTags: string[]
  availableTags: Tag[]
  onTagSelect: (tagIds: string[]) => void
  mode: 'any' | 'all'  // 匹配任意标签 或 全部匹配
}
```

搜索逻辑:
- "任意匹配": 文档有任一选中标签即显示
- "全部匹配": 文档必须有所有选中标签

---

## 4. 文档管理界面设计

### 4.1 文档中心页面

新增页面: `/dashboard/documents`

功能:
- 统一查看所有文档(跨知识库)
- 高级搜索和过滤
- 批量操作
- 多种视图模式

#### 4.1.1 页面布局

```
┌─────────────────────────────────────────────────────────────┐
│ 文档中心                              [上传文档] [+ 新建]    │
├─────────────────────────────────────────────────────────────┤
│ 🔍 搜索文档...                                    [高级搜索] │
├──────────────┬──────────────────────────────────────────────┤
│ 过滤器       │  视图: [列表] [网格] [表格]   排序: [最新]   │
│              │  ────────────────────────────────────────     │
│ 知识库       │  ☑ 全选 (显示 48 / 总共 156 个文档)         │
│ ☑ 全部(156)  │  ─────────────────────────────────────────── │
│ ☑ Docs (24)  │  📄 API Documentation.pdf                    │
│ ☐ Guides(18) │     [API] [Guide] [v2.0]                     │
│ ☐ FAQ (42)   │     Product Documentation • 2.4 MB • 3天前   │
│              │     相关性: ████████░░ 85%                    │
│ 标签         │     [查看] [编辑] [下载] [...]                │
│ ☐ API (42)   │  ─────────────────────────────────────────── │
│ ☐ Guide(38)  │  📄 Quick Start Guide.md                     │
│ ☐ Tutorial   │     [Guide] [Tutorial] [Beginner]            │
│              │     Product Documentation • 1.2 MB • 5天前   │
│ 文件类型     │     [查看] [编辑] [下载] [...]                │
│ ☑ PDF (89)   │  ─────────────────────────────────────────── │
│ ☑ MD (45)    │  📄 Architecture Overview.docx               │
│ ☐ DOCX (22)  │     [Architecture] [Design]                  │
│              │     Technical Guides • 3.1 MB • 1周前        │
│ 时间范围     │     [查看] [编辑] [下载] [...]                │
│ ○ 今天       │                                               │
│ ○ 本周       │  [加载更多...]                                │
│ ● 本月       │                                               │
│ ○ 全部       │                                               │
│              │                                               │
│ 状态         │                                               │
│ ☑ 就绪(150)  │                                               │
│ ☐ 处理中(6)  │                                               │
│              │                                               │
│ [重置过滤器] │                                               │
└──────────────┴──────────────────────────────────────────────┘
```

### 4.2 高级搜索功能

点击"高级搜索"弹出对话框:

```typescript
interface AdvancedSearchParams {
  keyword?: string              // 关键词
  knowledgeBases?: string[]     // 知识库
  tags?: string[]               // 标签
  fileTypes?: string[]          // 文件类型
  dateRange?: {
    from: Date
    to: Date
  }
  sizeRange?: {
    min: number  // MB
    max: number
  }
  status?: ('processing' | 'ready' | 'error')[]
  customFields?: {
    fieldId: string
    operator: 'equals' | 'contains' | 'greater_than' | 'less_than'
    value: any
  }[]
  sortBy?: 'name' | 'date' | 'size' | 'relevance'
  sortOrder?: 'asc' | 'desc'
}
```

### 4.3 文档详情页增强

路由: `/dashboard/documents/[id]`

增强功能:
1. **元数据编辑**
   - 标签管理
   - 自定义字段
   - 所属知识库

2. **关联文档**
   - 显示链接的文档
   - 添加/移除关联
   - 智能推荐相关文档

3. **版本历史** (可选)
   - 上传新版本
   - 版本对比
   - 回滚功能

4. **使用统计**
   - 被引用次数
   - 在哪些对话中使用
   - 查看记录

UI设计:
```
┌─────────────────────────────────────────────────────────┐
│ ← 返回文档列表                                           │
├─────────────────────────────────────────────────────────┤
│ 📄 API Documentation.pdf                                │
│ [API] [Guide] [v2.0]                          [编辑标签] │
├──────────────────┬──────────────────────────────────────┤
│ 预览             │  文档信息                             │
│                  │  ─────────────                        │
│ [PDF内容预览]    │  文件名: API Documentation.pdf        │
│                  │  大小: 2.4 MB                         │
│                  │  上传时间: 2024-01-15 14:30           │
│                  │  状态: ✓ 就绪                         │
│                  │                                       │
│                  │  所属知识库:                          │
│                  │  • Product Documentation              │
│                  │  • API Reference                      │
│                  │  [+ 添加到知识库]                     │
│                  │                                       │
│                  │  自定义字段:                          │
│                  │  版本: v2.0                           │
│                  │  作者: John Doe                       │
│                  │  审核状态: 已批准                      │
│                  │  [编辑]                               │
│                  │                                       │
│                  │  关联文档 (3):                        │
│                  │  • Quick Start Guide.md               │
│                  │  • Authentication.docx                │
│                  │  • API Changelog.md                   │
│                  │  [管理关联]                           │
│                  │                                       │
│                  │  被引用 (12次):                       │
│                  │  • Chat: "How to use API" (5次)      │
│                  │  • Chat: "Authentication" (7次)      │
│                  │                                       │
│ [下载] [删除]    │  [查看完整统计]                       │
└──────────────────┴──────────────────────────────────────┘
```

---

## 5. 实现路线图

### Phase 1: 基础架构 (1-2周)
- [ ] 扩展数据模型(TypeScript接口)
- [ ] 创建标签管理API接口
- [ ] 实现文档多知识库关联
- [ ] 数据库schema更新

### Phase 2: 标签系统 (1周)
- [ ] 标签管理页面 (`/dashboard/tags`)
- [ ] 标签CRUD功能
- [ ] 文档标签关联UI
- [ ] 标签过滤器组件

### Phase 3: 多知识库对话 (2周)
- [ ] 知识源选择器组件
- [ ] 对话配置系统
- [ ] 高级检索面板
- [ ] 更新ChatArea显示多来源
- [ ] API集成(多知识库检索)

### Phase 4: 文档管理中心 (1-2周)
- [ ] 文档中心页面 (`/dashboard/documents`)
- [ ] 高级搜索功能
- [ ] 文档详情页增强
- [ ] 批量操作功能
- [ ] 关联文档管理

### Phase 5: 优化和完善 (1周)
- [ ] 性能优化
- [ ] 用户体验优化
- [ ] 搜索相关性调优
- [ ] 添加快捷键支持
- [ ] 响应式设计完善

---

## 6. 技术实现要点

### 6.1 状态管理

建议使用React Context或Zustand管理全局状态:

```typescript
// stores/knowledge-base-store.ts
interface KnowledgeBaseStore {
  knowledgeBases: KnowledgeBase[]
  selectedKBIds: string[]
  setSelectedKBs: (ids: string[]) => void
  toggleKB: (id: string) => void
}

// stores/tag-store.ts
interface TagStore {
  tags: Tag[]
  selectedTags: string[]
  addTag: (tag: Tag) => void
  removeTag: (id: string) => void
  filterDocumentsByTags: (documents: Document[]) => Document[]
}

// stores/document-store.ts
interface DocumentStore {
  documents: Document[]
  filters: SearchFilters
  setFilters: (filters: SearchFilters) => void
  searchDocuments: (query: string) => Promise<Document[]>
}
```

### 6.2 性能优化

1. **虚拟滚动**: 大量文档列表使用react-virtual
2. **搜索防抖**: 使用useDebouncedCallback
3. **懒加载**: 文档预览按需加载
4. **缓存策略**: React Query缓存API响应

### 6.3 后端API设计

```typescript
// API Routes

// 标签相关
GET    /api/tags                          // 获取所有标签
POST   /api/tags                          // 创建标签
PUT    /api/tags/:id                      // 更新标签
DELETE /api/tags/:id                      // 删除标签
GET    /api/tags/:id/documents            // 获取标签下的文档

// 文档相关
GET    /api/documents                     // 获取文档列表(支持过滤)
GET    /api/documents/:id                 // 获取文档详情
POST   /api/documents/:id/tags            // 为文档添加标签
DELETE /api/documents/:id/tags/:tagId     // 移除文档标签
POST   /api/documents/:id/link            // 创建文档关联
GET    /api/documents/search              // 高级搜索

// 多知识库对话
POST   /api/chat/configured               // 创建配置化对话
POST   /api/chat/:id/message              // 发送消息(支持多KB)
GET    /api/chat/:id/config               // 获取对话配置
PUT    /api/chat/:id/config               // 更新对话配置

// 知识库相关
POST   /api/knowledge-bases/:id/documents // 添加文档到知识库
DELETE /api/knowledge-bases/:id/documents/:docId // 移除文档
```

### 6.4 搜索实现

使用Elasticsearch或类似全文搜索引擎:

```typescript
// 搜索配置
interface SearchConfig {
  indices: ['documents', 'knowledge_bases']
  query: {
    multi_match: {
      query: string
      fields: ['name^3', 'content^2', 'tags', 'description']
      type: 'best_fields'
      fuzziness: 'AUTO'
    }
  }
  filters: {
    terms?: { knowledgeBaseId: string[] }
    terms?: { tags: string[] }
    range?: { uploadedAt: { gte: Date; lte: Date } }
  }
  highlight: {
    fields: { content: {} }
  }
}
```

---

## 7. UI/UX 改进建议

### 7.1 快捷操作
- Cmd/Ctrl + K: 全局搜索
- Cmd/Ctrl + T: 添加标签
- Cmd/Ctrl + N: 新建对话/文档
- /: 聚焦搜索框

### 7.2 视觉设计
- 使用颜色区分不同知识库
- 标签使用彩色标记
- 文档状态使用图标+颜色
- 添加微动画提升体验

### 7.3 智能推荐
- 根据对话内容推荐相关文档
- 根据文档内容推荐标签
- 推荐相关知识库

### 7.4 协作功能(可选)
- 文档评论
- 分享对话
- 团队标签库

---

## 8. 移动端适配

针对现有的响应式设计优化:
- 标签用chip显示,支持横向滚动
- 过滤器改为底部抽屉
- 知识源选择器改为全屏模态
- 文档列表改为卡片式布局

---

## 9. 总结

本设计方案提供了:

1. **灵活的多知识库对话系统**: 允许用户动态选择多个知识源
2. **强大的标签系统**: 借鉴Paperless,支持层级和批量操作
3. **统一的文档管理中心**: 高级搜索、过滤和批量操作
4. **可扩展的架构**: 支持未来添加更多功能

关键优势:
- 前端统一迁移到 Vue 3 + Vite + TypeScript（目录：`ragflow/knowledge/frontend-vue`）
- 渐进式实现,可分阶段上线
- 充分利用现有Shadcn UI组件
- API设计清晰,便于前后端分离开发

建议优先实现Phase 1-3,快速验证核心功能,再根据用户反馈优化后续功能。

---

**Documentation Metadata**
- **Owner:** @rebeccaz4
- **Last Verified:** 2026-04-02
- **Status:** Active
- **Original Location:** `knowledge/doc/DESIGN_DOC.md`
