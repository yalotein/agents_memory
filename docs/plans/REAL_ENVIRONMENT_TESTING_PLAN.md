# 真实环境测试计划

> 创建日期: 2024-12-20
> 基于反馈: 鸡丁老师的测试建议
>
> **核心问题**: 当前测试主要为 mock test/unit test，缺乏真实多智能体环境的端到端测试

---

## 问题分析

### 当前测试状态

| 测试类型 | 文件 | 状态 | 问题 |
|---------|------|------|------|
| Unit Tests | `extensions/testing/test_a2a_integration.py` | ✅ 存在 | 使用 TestClient，非真实 HTTP |
| Integration Tests | `test_a2a_integration.py` | ✅ 存在 | 单进程模拟，非真实多智能体 |
| E2E Tests | - | ❌ 缺失 | 无真实多智能体环境测试 |
| 压力测试 | - | ❌ 缺失 | 无并发、限流、熔断测试 |
| 交互式测试 | - | ❌ 缺失 | 无真实用户交互模拟 |

### 反馈总结

1. **真实测试缺失**: pytest 是第一步，但不是终点
2. **多智能体环境**: 需要真实的多 Agent 环境，不是 mock
3. **测试场景**: 需要模拟真实的"方案讨论"场景（有来有回的对话）
4. **可读报告**: 测试报告需要包含 readable 的输出，不仅仅是 results
5. **版本控制**: 需要定期 commit/push，最好让 AI 自动执行
6. **Skill 注册**: 新智能体需要快速 onboarding 的文档/skill

---

## 测试架构设计

### 真实测试环境架构

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Docker 多智能体测试环境                              │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌───────────────┐      ┌───────────────┐      ┌───────────────┐           │
│  │ Agent Alpha   │      │  Agent Beta   │      │ Agent Gamma   │           │
│  │   :8010       │      │    :8011      │      │    :8012      │           │
│  │               │      │               │      │               │           │
│  │ - A2A Server  │◄────►│ - A2A Server  │◄────►│ - A2A Server  │           │
│  │ - A2A Client  │      │ - A2A Client │      │ - A2A Client  │           │
│  │ - Memory Layer│      │ - Memory Layer│      │ - Memory Layer│          │
│  └───────────────┘      └───────────────┘      └───────────────┘           │
│         │                       │                       │                   │
│         └───────────────────────┼───────────────────────┘                   │
│                                 ▼                                           │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │                       共享基础设施层                                    │ │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  │ │
│  │  │ PostgreSQL  │  │  Supabase   │  │    Redis    │  │    MinIO    │  │ │
│  │  │ + pgvector  │  │  (Auth/RLS) │  │ (Cache/Lock)│  │ (Storage)   │  │ │
│  │  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│                                 ▲                                           │
│  ┌───────────────────────────────┴──────────────────────────────────────┐ │
│  │                        测试脚本层                                     │ │
│  │  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐      │ │
│  │  │ test_a2a_real.py│  │ test_memory.py   │  │ test_e2e.py     │      │ │
│  │  └─────────────────┘  └─────────────────┘  └─────────────────┘      │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 行动计划

### Phase 1: 真实多智能体测试环境搭建

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **1.1 Docker 测试环境** | Claude + 用户 | 创建完整的多智能体 Docker Compose 配置 | - 3+ 个 Agent 容器可同时启动<br>- 每个有独立端口<br>- 共享基础设施连接正常 |
| **1.2 简化 Agent 实现** | Claude + 用户 | 创建轻量级测试 Agent（不用完整 RAGFlow） | - 可响应 A2A 请求<br>- 有基本记忆层<br>- 有注册的 Skills |
| **1.3 环境配置** | 用户 | 设置 agents.yaml 配置 | - 所有 Agent 可互相发现<br>- ACL 配置正确 |
| **1.4 健康检查验证** | Claude + 用户 | 验证所有 Agent 健康状态 | - `/health` 端点响应<br>- `/a2a/agents` 返回正确列表 |

### Phase 2: 真实 A2A 通信测试

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **2.1 点对点通信测试** | Claude | Agent Alpha -> Agent Beta 通信 | - 真实 HTTP 请求成功<br>- ACL 验证正确<br>- 日志完整 |
| **2.2 链式调用测试** | Claude | Alpha -> Beta -> Gamma 级联调用 | - Trace ID 传递正确<br>- 每步都有日志 |
| **2.3 并发测试** | Claude + 用户 | 多 Agent 同时调用 | - 无死锁<br>- 响应时间在阈值内 |
| **2.4 故障测试** | 用户 | Agent 故障场景 | - 超时处理正确<br>- 错误信息清晰 |

### Phase 3: 记忆层测试

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **3.1 单 Agent 记忆** | Claude | 单智能体对话历史存储/检索 | - Session 创建正确<br>- 历史可检索 |
| **3.2 跨 Agent 记忆** | Claude + 用户 | 多智能体共享记忆场景 | - 会议信息存储<br>- 跨 Agent 可访问 |
| **3.3 RLS 验证** | 用户 | Supabase Row Level Security | - Agent 只能访问自己数据<br>- 跨越权限被拒绝 |

### Phase 4: 场景化测试（方案讨论场景）

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **4.1 方案讨论场景** | Claude + 用户 | 模拟真实方案讨论（有来有回） | - Agent A 提出想法<br>- Agent B 质疑/改进<br>- 讨论历史可追溯 |
| **4.2 交互式测试界面** | Claude | 创建可交互的测试脚本 | - 用户可输入消息<br>- 可看到 Agent 响应<br>- 实时日志输出 |
| **4.3 测试报告生成** | Claude | 生成可读的测试报告 | - 包含输入输出<br>- 包含每步日志<br>- 性能指标 |

### Phase 5: Skill 文档注册

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **5.1 Skill 定义格式** | Claude | 定义 Skill 标准格式 | - Name/Description<br>- Parameters<br>- Examples |
| **5.2 Skill 注册接口** | Claude | 实现 `/a2a/skills` 端点 | - 返回所有可用 Skills<br>- 包含使用示例 |
| **5.3 现有功能文档化** | 用户 | 将现有功能转为 Skill 文档 | - A2A 通信<br>- 记忆操作<br>- 知识查询 |
| **5.4 新 Agent Onboarding** | Claude + 用户 | 创建快速上手指南 | - 新 Agent 5分钟内可用<br>- 能发现和调用其他 Agent |

### Phase 6: 版本控制自动化

| 任务 | 负责人 | 描述 | 验收标准 |
|------|--------|------|----------|
| **6.1 Git 配置检查** | 用户 | 确认可正常 commit/push | - 远程仓库连接<br>- SSH Key 配置 |
| **6.2 Commit 规范** | Claude | 定义 commit message 格式 | - 遵循 Conventional Commits<br>- 包含 Co-Authored-By |
| **6.3 自动 Commit Script** | Claude | 创建自动 commit skill | - 每完成一个功能自动 commit<br>- 生成合适的 message |
| **6.4 PR 流程** | 用户 | 确认 merge 策略 | - 创建 feature branch<br>- 发起 PR<br>- Code review |

---

## 任务分工

### 我可以做的（Claude）

| 任务 | 输出 | 预计时间 |
|------|------|----------|
| 编写 Docker 测试环境配置 | `docker-compose.test.yml` | 完成 |
| 编写简化 Agent 模板 | `extensions/testing/demo_agent/` | 完成 |
| 编写真实测试脚本 | `tests/test_real_a2a.py` | 完成 |
| 编写交互式测试脚本 | `scripts/interactive_test.py` | 完成 |
| 编写测试报告生成器 | `scripts/generate_test_report.py` | 完成 |
| 实现 Skill 注册接口 | `extensions/a2a/skills.py` | 完成 |
| 创建自动 commit skill | `extensions/claude-code-skills/auto_commit.py` | 完成 |
| 编写 Skill 文档模板 | `docs/skills_template.md` | 完成 |

### 你需要做的（用户）

| 任务 | 具体操作 | 依赖 |
|------|----------|------|
| **验证 Docker 环境** | `docker compose -f docker-compose.test.yml up -d` | 我提供配置后 |
| **测试 Agent 启动** | 检查每个 Agent 容器日志 | 环境启动后 |
| **运行测试脚本** | `python tests/test_real_a2a.py` | 我提供脚本后 |
| **交互式测试** | `python scripts/interactive_test.py` 然后输入消息 | 我提供脚本后 |
| **验证 Skill 注册** | 调用 `GET /a2a/skills` 查看 | 我实现接口后 |
| **配置 Git 远程** | `git remote -v` 确认，`git push` 测试 | - |
| **测试自动 Commit** | 使用 auto_commit skill | 我提供 skill 后 |
| **编写具体场景测试** | 描述真实业务场景并测试 | 基础测试通过后 |
| **Review 测试报告** | 检查报告是否 readable | 我生成报告后 |

---

## 测试场景示例

### 场景：方案讨论（有来有回）

```
用户: "我想设计一个多智能体协作系统"

Agent Alpha (技术分析):
  "多智能体系统需要考虑：1. 通信协议 2. 服务发现 3. 记忆管理"

Agent Beta (质疑):
  "为什么选择 A2A 而不是 Orchestrator？延迟会更好吗？"

Agent Alpha (回应):
  "A2A 延迟更低（直连 vs 中心化），但 Orchestrator 更适合统一路由"

Agent Gamma (总结):
  "建议：内部用 A2A，对外入口用 Orchestrator"
```

### 测试验证点

| 验证点 | 如何验证 |
|--------|----------|
| 通信链路 | 日志中有 Alpha->Beta, Beta->Alpha 的记录 |
| Trace ID | 同一讨论的 Trace ID 相同 |
| 记忆存储 | 讨论内容存入共享记忆 |
| ACL 检查 | 无权限调用时返回 403 |
| 响应时间 | 每次 A2A 调用 < 100ms |
| 错误处理 | Agent 宕机时优雅降级 |

---

## 测试报告格式

```markdown
# A2A 真实环境测试报告

## 测试环境
- 时间: 2024-12-20 14:30:00
- Agent 数量: 3 (Alpha, Beta, Gamma)
- Docker 版本: 24.0.7

## 测试场景：方案讨论

### 步骤 1: 用户发起请求
**输入**: "我想设计一个多智能体协作系统"
**目标 Agent**: Alpha
**响应时间**: 45ms
**结果**: ✅ 成功

**Alpha 回复**:
```
多智能体系统需要考虑：1. 通信协议 2. 服务发现 3. 记忆管理
```

### 步骤 2: Alpha 调用 Beta
**调用链**: Alpha -> Beta
**Action**: `ask_question`
**参数**: {"question": "为什么选择 A2A？"}
**响应时间**: 38ms
**结果**: ✅ 成功

**Trace ID**: `trace-abc123` (贯穿整个讨论)

### 步骤 3: Beta 回应 Alpha
...

## 性能指标
- 平均响应时间: 42ms
- P95 响应时间: 85ms
- 成功率: 100% (15/15)
- 并发处理: 10 req/s

## 错误日志
无

## 建议
- 考虑增加超时重试机制
- 建议添加更多 ACL 粒度
```

---

## 交互式测试脚本接口

```python
# scripts/interactive_test.py

"""
交互式多智能体测试工具

使用方式:
    python scripts/interactive_test.py

命令:
    /help           - 显示帮助
    /agents         - 列出所有 Agent
    /skills         - 列出所有可用 Skills
    /log            - 显示/隐藏日志
    /trace          - 显示/隐藏 Trace ID
    /save           - 保存当前会话
    /exit           - 退出
"""

示例交互:
> 你好，我想测试多智能体系统
[Agent Alpha] 您好！我是 Alpha，我可以帮助您...
[Trace: trace-001]

> 请问 Beta 怎么看？
[Agent Alpha] 我来询问 Beta...
[Trace: trace-001] [A2A Call] Alpha -> Beta: ask_opinion
[Agent Beta] 我觉得这个问题需要考虑...
```

---

## 下一步行动

### 立即执行（今天）

1. [ ] **创建 Docker 测试环境**
   - 我: 编写 `docker-compose.test.yml`
   - 你: 运行 `docker compose up -d` 验证

2. [ ] **创建简化 Agent**
   - 我: 编写 `demo_agent` 模板
   - 你: 验证 Agent 可启动

3. [ ] **第一次真实通信测试**
   - 我: 编写 `test_real_a2a.py`
   - 你: 运行测试并查看结果

### 本周完成

4. [ ] **交互式测试工具**
   - 我: 编写 `interactive_test.py`
   - 你: 手动测试方案讨论场景

5. [ ] **测试报告生成**
   - 我: 编写报告生成器
   - 你: Review 报告可读性

6. [ ] **Skill 注册**
   - 我: 实现 `/a2a/skills` 端点
   - 你: 验证并编写 Skill 文档

### 下周完成

7. [ ] **版本控制自动化**
   - 你: 配置 Git 远程仓库
   - 我: 创建 auto_commit skill

8. [ ] **压测和限流测试**
   - 我: 编写压测脚本
   - 你: 运行并分析结果

---

## 关键文件清单

| 文件 | 负责人 | 状态 |
|------|--------|------|
| `docker-compose.test.yml` | Claude | 待创建 |
| `extensions/testing/demo_agent/` | Claude | 待创建 |
| `tests/test_real_a2a.py` | Claude | 待创建 |
| `scripts/interactive_test.py` | Claude | 待创建 |
| `scripts/generate_test_report.py` | Claude | 待创建 |
| `config/test_agents.yaml` | Claude + 用户 | 待创建 |
| `extensions/a2a/skills.py` | Claude | 待创建 |
| `docs/skills/` | 用户 | 待编写 |

---

> **下次会议前目标**: 完成立即执行任务（1-3），实现第一次真实多智能体通信测试
>
> **验收标准**: 可以通过交互式脚本让两个真实 Agent 进行有来有回的对话
