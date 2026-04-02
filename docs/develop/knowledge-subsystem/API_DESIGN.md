# API 设计与前后端约定

本文档定义知识库系统的 HTTP API 设计规范，包括：

- 统一的响应契约
- 字段命名策略
- 路由与接口命名规范
- 前端 API 服务层的分层设计

> 目标：前后端围绕同一份契约协作，前端通过统一的服务层访问后端，避免在组件中直接使用 `fetch`/`axios`。

---

## 1. 统一响应契约

所有业务接口统一使用响应包裹结构，在前端对应 `frontend/types/index.ts` 中的类型：

```ts
export interface ApiResponse<T> {
  data: T
  message?: string
  status: 'success' | 'error'
}

export interface PaginatedResponse<T> {
  data: T[]
  total: number
  page: number
  pageSize: number
  hasMore: boolean
}
```

### 1.1 成功响应

- HTTP 状态码：`2xx`
- Body 结构：

```jsonc
{
  "status": "success",
  "data": { /* 具体业务数据 */ },
  "message": "可选的说明信息"
}
```

前端约定：

- React Query hooks 和服务层函数只关心 `data` 字段，返回值为业务模型（如 `KnowledgeBase[]`），不向上暴露 `ApiResponse` 包裹。
- 如需使用 `message`，在服务层统一处理。

### 1.2 失败响应

- HTTP 状态码：`4xx / 5xx`
- Body 建议仍保持统一结构：

```jsonc
{
  "status": "error",
  "data": null,
  "message": "错误描述信息（用于展示给用户或日志）"
}
```

前端约定：

- Axios 响应拦截器在 `frontend/lib/api/client.ts` 中，将错误统一转换为 `Error`，错误文案优先取 `response.data.message`。
- 上层调用（React Query mutation / query）只处理抛出的 `Error` 对象，不直接解析错误响应体。

---

## 2. 字段命名策略

### 2.1 前端 TypeScript 模型

- 一律采用 **camelCase**。
- 示例：
  - `knowledgeBaseIds`
  - `createdAt`
  - `isGlobal`
  - `documentCount`

对应定义见 `frontend/types/index.ts`：

- `KnowledgeBase`
- `Tag`
- `Document`
- `ChatConfig`
- `Message`
 等。

### 2.2 HTTP API 路径与参数

为兼顾 Python/FastAPI 的习惯以及前端的可读性，约定如下：

- **URL 路径**：
  - 资源名使用 **复数、kebab-case**。
  - 示例：
    - `/knowledge-bases`
    - `/documents`
    - `/chat/configured`
    - `/chat/config/{config_id}`

- **Query / Body 字段**：
  - 与后端内部命名保持一致，优先使用 **snake_case**，特别是 ID 列表、过滤条件等。
  - 示例：
    - `knowledge_base_ids`
    - `tag_ids`
    - `file_types`
    - `sort_by`
    - `sort_order`

当前前端已经遵循该约定，例如：

- 文档过滤：`GET /documents?knowledge_base_ids=...&tag_ids=...`
- 批量打标签：`POST /documents/tags`，Body：

```jsonc
{
  "document_ids": ["doc-1", "doc-2"],
  "tag_ids": ["tag-1", "tag-2"]
}
```

### 2.3 前后端字段映射

- 前端模型字段为 camelCase，例如 `selectedKnowledgeBases`。
- 对应的请求 / 响应字段：
  - 请求 Body / Query 中，按需要转换为 snake_case（服务层负责）。
  - 响应 Body 建议直接使用 camelCase，以减少转换开销；如需保持后端 snake_case，则在服务层集中做转换。

示例：创建配置化对话（前端输入模型）：

```ts
interface CreateConfiguredChatInput {
  knowledgeBaseIds: string[]
  documentIds?: string[]
  tagIds?: string[]
  name?: string
}
```

发送给后端的请求 Body（由服务层转换）：

```jsonc
{
  "knowledge_base_ids": ["kb-1", "kb-2"],
  "document_ids": ["doc-1"],
  "tag_ids": ["tag-1", "tag-2"],
  "name": "Product QA Session"
}
```

---

## 3. 路由与接口命名规范

### 3.1 知识库（Knowledge Bases）

基础路径：`/knowledge-bases`

- `GET /knowledge-bases` → 列表
- `GET /knowledge-bases/{id}` → 详情
- `POST /knowledge-bases` → 创建
- `PUT /knowledge-bases/{id}` → 更新
- `DELETE /knowledge-bases/{id}` → 删除
- `POST /knowledge-bases/{id}/documents` → 添加文档到知识库
  - Body: `{ "document_id": "doc-id" }`
- `DELETE /knowledge-bases/{id}/documents/{document_id}` → 从知识库移除文档

### 3.2 标签（Tags）

基础路径：`/tags`

- `GET /tags` → 标签列表
- `GET /tags/{id}` → 标签详情
- `POST /tags` → 创建标签
- `PUT /tags/{id}` → 更新标签
- `DELETE /tags/{id}` → 删除标签
- `GET /tags/{id}/documents` → 获取标签下文档列表

### 3.3 文档（Documents）

基础路径：`/documents`

- `GET /documents` → 文档列表（支持过滤）
  - Query 参数：
    - `knowledge_base_ids`
    - `tag_ids`
    - `file_types`
    - `status`
    - `keyword`
    - `date_range`
    - `sort_by`
    - `sort_order`
- `GET /documents/{id}` → 文档详情
- `POST /documents/upload` → 上传文档（`multipart/form-data`）
- `PUT /documents/{id}` → 更新文档元数据
- `DELETE /documents` → 批量删除，Body：`{ "ids": ["id1", "id2"] }`
- `GET /documents/{id}/download` → 下载文档（二进制流）
- `POST /documents/tags` → 批量为文档添加标签
  - Body：`{ "document_ids": [...], "tag_ids": [...] }`
- `DELETE /documents/tags` → 批量移除文档标签
  - Body：同上
- `POST /documents/search` → 高级搜索（Body 为 `SearchFilters` 对象）

### 3.4 对话（Chat）

基础路径：`/chat`

- `GET /chat/{chat_id}/messages` → 获取对话消息列表
- `POST /chat/{chat_id}/message` → 发送消息
  - Body：`{ "message": string, "config_id"?: string }`
- `POST /chat/configured` → 创建配置化对话
  - Body：`{ "knowledge_base_ids": [...], "document_ids"?: [...], "tag_ids"?: [...], "name"?: string }`
  - 返回：`{ "chatId": string, "configId": string }`
- `GET /chat/config/{config_id}` → 获取对话配置
- `PUT /chat/config/{config_id}` → 更新对话配置
  - Body：`{ "knowledge_base_ids"?: [...], "document_ids"?: [...], "tag_ids"?: [...], "search_scope"?: string }`

---

## 4. 前端 API 服务层分层设计

前端遵循「组件 → Hooks → 服务层 → HTTP 客户端」的分层：

1. **HTTP 客户端层**
   - `frontend/lib/api/client.ts`
   - 封装 Axios 实例、基础配置、认证与错误处理。

2. **领域服务层（本次新增）**
   - 文件位置：
     - `frontend/lib/api/knowledgeBases.ts`
     - `frontend/lib/api/tags.ts`
     - `frontend/lib/api/documents.ts`
     - `frontend/lib/api/chat.ts`
   - 职责：
     - 只暴露「业务语义」函数，不暴露 HTTP 细节。
     - 负责路径、参数、字段命名转换。
     - 返回值为领域模型（如 `KnowledgeBase[]`），而不是 `ApiResponse`。

   示例（概念示例，具体实现见代码）：

   ```ts
   // lib/api/knowledgeBases.ts
   export async function getKnowledgeBases(): Promise<KnowledgeBase[]> { ... }

   export async function createKnowledgeBase(
     payload: KnowledgeBaseFormData
   ): Promise<KnowledgeBase> { ... }
   ```

3. **数据访问 Hooks 层**
   - 文件位置：
     - `frontend/hooks/useKnowledgeBases.ts`
     - `frontend/hooks/useTags.ts`
     - `frontend/hooks/useDocuments.ts`
     - `frontend/hooks/useChat.ts`
   - 职责：
     - 基于 React Query 调用服务层函数。
     - 管理缓存、刷新策略、加载和错误状态。
   - 示例：

   ```ts
   // hooks/useKnowledgeBases.ts
   import { getKnowledgeBases } from '@/lib/api/knowledgeBases'

   export function useKnowledgeBases() {
     return useQuery({
       queryKey: ['knowledgeBases'],
       queryFn: getKnowledgeBases,
     })
   }
   ```

4. **UI 组件层**
   - 只能使用 Hooks 或服务层函数，不得直接使用 `fetch` 或 `axios`。
   - 不再直接引用 `apiClient`。

---

## 5. 使用规范总结

- **接口契约**：所有业务接口返回 `ApiResponse<T>`，错误通过 HTTP 状态码 + `message` 表达。
- **字段命名**：
  - 前端类型与组件统一使用 camelCase。
  - API 路径使用 kebab-case 复数名词。
  - Query / Body 字段采用 snake_case，由服务层负责转换。
- **调用封装**：
  - 仅在 `lib/api/*.ts` 中使用 `apiClient`（axios）。
  - React 组件只通过自定义 Hooks（或必要时直接通过服务层函数）访问数据。
- **组件规范**：
  - 新增后端接口时，先在服务层添加对应函数，再在 Hooks 中封装为 React Query Hook，最后在组件中使用 Hook。

如需调整后端字段或路由，只需同步更新：

- 本文档中的约定
- `frontend/lib/api/*.ts` 中的服务函数

即可保持前后端的一致性和可维护性。


---

**Documentation Metadata**
- **Owner:** @rebeccaz4
- **Last Verified:** 2026-04-02
- **Status:** Active
- **Original Location:** `knowledge/doc/API_DESIGN.md`

