## 文档任务调度 API 规范（v1）

本规范对齐 ragflow 现有实现（见 `api/apps/document_app.py` 与 `api/apps/scheduler_app.py`），在其基础上完善接口文档，覆盖：
- 触发文档处理的业务入口（document 模块）
- 调度系统网关（scheduler 模块，作为上游调度系统的反向代理）
- 任务负载结构与错误/超时语义
并提供统一的 Input/Output/Why/References/Calls/Example 说明，便于前后端与下游调度系统协作。

---

### 认证与通用约定
- 认证
  - Headers
    - Authorization: Bearer <token>（required）
    - 注：当前实现未内建 Idempotency-Key（可通过上游调度系统或业务 dedupKey 实现）
  - 时区与时间格式：ISO8601 UTC（示例：2025-11-21T09:15:00Z）
- 错误返回（统一结构）
  - 结构：`{ code: string, message: string, details?: object }`
  - 常见错误码：
    - UNAUTHORIZED：鉴权失败或缺失
    - FORBIDDEN：权限不足
    - INVALID_ARGUMENT：参数缺失或格式错误
    - NOT_FOUND：资源不存在
    - CONFLICT：资源冲突（如重复提交、状态不允许）
    - RATE_LIMITED：达到频控阈值
    - FAILED_PRECONDITION：前置条件未满足（如文档状态不合法）
    - DEADLINE_EXCEEDED：任务超时
    - INTERNAL / UNAVAILABLE：服务内部错误或下游不可用
- 速率限制
  - 响应头：`X-RateLimit-Limit` `X-RateLimit-Remaining` `X-RateLimit-Reset`

---

### 核心数据模型（与现有实现对齐）

- DocumentRef（文档引用）
  - `id` (string, required)：系统内文档唯一标识
  - 存储定位（由系统内部解析提供，不对前端开放设置）：
    - `bucket` (string, required)
    - `name` (string, required)：对象名（键）

- Language（语言）
  - `lang` (string, required)：BCP-47 / ISO 639 语言代码，如 `"zh-CN"`, `"en"`, `"ja"`

- Scheduler Job Payload（投递至上游调度系统的负载，见下方 Calls）
  - `type` (string, required)：当前实现固定为 `"document_parse"`
  - `priority` (integer, required)：优先级（`_scheduler_submit_document_job` 以整型传递）
  - `document` (object, required)：文档元数据（包含文档 ID、KB、解析器信息等）
  - `storage` (object, required)：存储定位 `{ bucket: string, name: string }`
  - 注：该结构由后端在触发处理时组装，前端仅需提供 `doc_id` 等业务参数

---

## 路由（与 ragflow 现有实现对齐）

下面两组接口分别位于不同蓝图：
- Document 业务接口：`/{API_VERSION}/document/...`（触发/管理文档处理）
- Scheduler 网关接口：`/{API_VERSION}/scheduler/...`（转发到上游调度系统）

### POST /{API_VERSION}/document/run — 批量触发/取消文档处理
标题: 根据文档 ID 列表触发解析流程，或取消运行中的任务（内部若存在 Pipeline 则走 Dataflow，否则尝试投递到调度系统）

Input:
  - Headers:
      - Authorization (string, required): Bearer <token>
  - Body (application/json)，与 `api/apps/document_app.py#run` 对齐：
      - doc_ids (string[], required): 文档 ID 列表
      - run (string, required, enum={"running","cancel"}): 运行或取消
      - delete (bool, optional, default=false): 重新运行前是否清理旧任务与索引
  - 上下文:
      - requestId: 日志与审计跟踪
  - 依赖:
      - 调度系统可达（不可达时自动回退至内置队列）

Output:
  - 200 OK:
    - { "data": true }（或详细错误）
  - side effects:
    - 对每个文档：
      - 若 `pipeline_id` 存在：调用 `queue_dataflow(...)`
      - 否则：尝试 `_scheduler_submit_document_job(...)`；失败则 `queue_tasks(...)`
    - 更新文档运行状态、清理索引（当 delete=true）
  - errors:
    - AUTHENTICATION_ERROR: 无权限
    - ARGUMENT_ERROR: 参数错误
    - DATA_ERROR / SERVER_ERROR: 内部异常
    - FAILED_PRECONDITION: 文档/租户状态不满足
    - UNAUTHORIZED / FORBIDDEN / RATE_LIMITED / INTERNAL

Why:
  - 业务入口保持稳定，内部根据文档与流水线情况选择最佳执行路径；上游调度不可用时自动降级，保证可用性。

References:
  - OpenAPI 3.1
  - Microsoft REST API Guidelines

Calls:
  - `DocumentService.*`（多处）：校验访问/获取租户与文档信息
  - `File2DocumentService.get_storage_address`：解析存储位置
  - `_scheduler_submit_document_job` (`api/apps/document_app.py`)：向调度系统投递
  - `queue_tasks` / `queue_dataflow`：内部队列回退/流水线调度

Example:
  - 输入:
    { "doc_ids": ["doc_abc123","doc_9x7k2"], "run": "running", "delete": true }
  - 输出:
    { "data": true }
  - 边界/错误:
    - AUTHENTICATION_ERROR: 当前用户无权限访问其中某个文档

---

### Scheduler 网关（反向代理到上游调度系统）
蓝图位置：`api/apps/scheduler_app.py`，注册路径：`/{API_VERSION}/scheduler`

环境变量：
- SCHEDULER_BASE_URL（必需，例：`http://scheduler:8080`）
- SCHEDULER_TIMEOUT_MS（可选，默认 30000）
- SCHEDULER_SERVICE_TOKEN（可选，若来向无 Authorization 则使用）
- SCHEDULER_ENABLE_ADMIN_ROUTES（可选，"true" 时开放 admin 路由）

公共转发行为：
- 传递 Accept 与 Content-Type
- 优先转发来向 Authorization；否则使用 SCHEDULER_SERVICE_TOKEN
- 错误映射：
  - 上游超时：http 504 `{ "error": "Upstream timeout" }`
  - 其他上游异常：http 502 `{ "error": "Upstream error", "detail": "..." }`

路由清单：

1) POST /{API_VERSION}/scheduler/jobs — 提交作业
标题: 直接向上游调度投递作业（前端通常不直接调用，建议通过 `/document/run`）

Calls:
  - 上游：POST `{SCHEDULER_BASE_URL}/jobs`
  - 典型负载（与 `_scheduler_submit_document_job` 对齐）：
    ```json
    {
      "type": "document_parse",
      "priority": 0,
      "document": { "...": "系统注入完整文档元数据" },
      "storage": { "bucket": "kb_xxx", "name": "object_key" }
    }
    ```

Example:
  - 输入: POST /v1/scheduler/jobs（body 同上）
  - 输出: 202/201/200（由上游决定）

---

2) GET /{API_VERSION}/scheduler/jobs — 列举作业
标题: 代理上游作业列表（有限查询参数）

Input:
  - Headers:
      - Authorization (string, required)
  - Query:
      - state (string, optional)
      - limit (int, optional)
      - offset (int, optional)

Output:
  - 200 OK: 透传上游返回
  - 502 / 504: 见上

---

3) POST /{API_VERSION}/scheduler/jobs/dry-run — 干跑校验
标题: 将作业负载提交给上游进行可行性/配额/资源校验，不实际执行

Input:
  - Headers:
      - Authorization (string, required)
  - Body:
      - 与 POST /scheduler/jobs 相同

Output:
  - 200/4xx：由上游决定（通常 2xx 表示校验通过）

---

4) GET /{API_VERSION}/scheduler/jobs/{job_id} — 查询作业
标题: 获取单个作业状态

Input:
  - Headers:
      - Authorization (string, required)
  - Params:
      - job_id (string, required)

Output:
  - 200 OK: 透传上游返回

---

5) POST /{API_VERSION}/scheduler/jobs/{job_id}/cancel — 取消作业
标题: 取消排队或运行中的作业

Input:
  - Headers:
      - Authorization (string, required)
  - Params:
      - job_id (string, required)

Output:
  - 200/202：由上游决定

---

6) GET /{API_VERSION}/scheduler/jobs/{job_id}/logs — 作业日志
标题: 获取作业运行日志（游标式）

Input:
  - Headers:
      - Authorization (string, required)
  - Params:
      - job_id (string, required)
  - Query:
      - offset (string, optional)

Output:
  - 200 OK: 透传上游返回

---

## Webhook（可选：若上游调度支持）
当前仓库未提供 Webhook 接入实现。若启用，请采用 HMAC-SHA256 验签、5 分钟重放保护、至少一次投递重试策略。

---

## 安全与隐私
- 不在错误信息中泄露内部实现与堆栈
- 日志脱敏（token、签名、用户标识）
- Scheduler 网关对上游仅透传必要头部，X-* 自定义头透传

---

## 典型调用链登记（Calls）
- 被调用内部模块
  - `document_app.run` (`api/apps/document_app.py#run`): 触发入口
  - `_scheduler_submit_document_job` (`api/apps/document_app.py#L55-L101`): 组装并投递作业
  - `queue_tasks` / `queue_dataflow` (`api/db/services/task_service.py`): 内部回退与流水线
  - `scheduler_app` (`api/apps/scheduler_app.py`): 上游网关
- 外部依赖
  - 消息队列/协调器（如 Redis/Arq、RabbitMQ、Kafka）：投递与调度，注意超时/重试
  - 对象存储（S3/MinIO/OSS/GCS）：结果与中间产物持久化
  - 向量/检索引擎（ES/Vespa/FAISS/PGVector）：索引构建
  - LLM/Embedding 提供方：模型限额与重试策略

---

## 最小可复现请求/响应
1) 触发文档处理（业务入口）
Request:
POST /v1/document/run
Authorization: Bearer <token>
Body:
{
  "doc_ids": ["doc_abc123"],
  "run": "running",
  "delete": true
}
Response (200):
{ "data": true }

2) 直接投递到调度（不推荐由前端直接调用）
POST /v1/scheduler/jobs
Authorization: Bearer <token>
Body:
{
  "type": "document_parse",
  "priority": 0,
  "document": { "...": "系统注入完整文档元数据" },
  "storage": { "bucket": "kb_foo", "name": "bar.pdf" }
}
-> 上游返回 200/201/202（由上游定义）

3) 查询作业
GET /v1/scheduler/jobs/<job_id>
-> 200 { ...上游结构... }

4) 获取日志
GET /v1/scheduler/jobs/<job_id>/logs?offset=12345
-> 200 { ...上游结构... }

---

## 设计原因（Why）摘要
- 以 `/document/run` 统一业务入口，避免前端感知内部队列/上游差异
- 通过 `scheduler_app` 做到与上游的解耦与超时/错误隔离（502/504 语义明确）
- 上游不可达时自动降级到本地队列，保证任务可用性
- 负载结构最小必要，调度系统感知文档元与存储定位即可执行解析流程


---

**Documentation Metadata**
- **Owner:** @rebeccaz4
- **Last Verified:** 2026-04-02
- **Status:** Active
- **Original Location:** `explaination/API.md`
