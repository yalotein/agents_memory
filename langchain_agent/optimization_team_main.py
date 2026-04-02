"""
RAGFlow LangChain Agent 优化团队 - 主程序

这个程序让四个角色的 Agent 协作：
1. 加载各自的配置文件（技能、指南、上下文）
2. 讨论和 review 优化提案
3. 根据讨论结果执行任务

Usage:
    python optimization_team_main.py
"""

import asyncio
import json
from pathlib import Path
from typing import Dict, List, Any
from dataclasses import dataclass

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage
)
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver


# =============================================================================
# 配置加载器
# =============================================================================

class AgentConfig:
    """Agent 配置"""

    def __init__(self, role_name: str, base_path: Path):
        self.role_name = role_name
        self.base_path = base_path / role_name

        self.skills = self._load_file("skills.md")
        self.guidelines = self._load_file("guidelines.md")
        self.context = self._load_file("context.md")

    def _load_file(self, filename: str) -> str:
        """加载文件内容"""
        file_path = self.base_path / filename
        if file_path.exists():
            return file_path.read_text(encoding="utf-8")
        return f"# {filename} - 文件不存在"


def load_all_configs() -> Dict[str, AgentConfig]:
    """加载所有 Agent 配置"""
    base_path = Path(__file__).parent / "agents"

    roles = ["frontend_engineer", "backend_engineer", "agent_engineer", "qa_engineer"]

    configs = {}
    for role in roles:
        configs[role] = AgentConfig(role, base_path)

    return configs


# =============================================================================
# Agent State
# =============================================================================

@dataclass
class PlanReview:
    """Plan 审查结果"""
    approved: bool
    suggestions: List[str]
    concerns: List[str]
    priority_changes: List[Dict[str, Any]]


class TeamState(Dict[str, Any]):
    """团队状态"""
    messages: List[BaseMessage]
    current_phase: str
    active_agent: str | None
    configs: Dict[str, AgentConfig]
    plan_review: PlanReview | None
    tasks_assigned: List[Dict[str, Any]]
    progress: float


# =============================================================================
# Agent Nodes
# =============================================================================

async def review_plan_node(state: TeamState) -> Dict[str, Any]:
    """审阅优化提案节点"""
    config = state["configs"][state["active_agent"]]

    review_prompt = f"""
你是 {state['active_agent']}，正在审阅《RAGFlow LangChain Agent 优化提案》。

## 你的专业技能

{config.skills}

## 你需要注意的指南

{config.guidelines}

## 项目上下文

{config.context}

## 任务

请基于你的专业角度，审阅优化提案，并提供：

1. **是否同意当前计划**（从你的专业角度）
2. **你的建议**（如何改进）
3. **你的担忧**（可能的问题）
4. **优先级调整**（哪些应该先做）

请以结构化的方式回复，包含以下部分：

### 📋 审阅意见

**总体评价**: [同意/有条件同意/不同意]

**建议**:
- ...

**担忧**:
- ...

**优先级建议**:
- ...

请给出专业、具体的反馈。
"""

    return {
        "messages": [AIMessage(content=review_prompt, name=state["active_agent"])]
    }


async def discuss_plan_node(state: TeamState) -> Dict[str, Any]:
    """讨论 Plan 节点（收集所有反馈）"""
    # 收集所有 Agent 的意见
    messages = state["messages"]

    # 这里可以用 LLM 来综合讨论，简化版直接返回汇总
    discussion_summary = f"""
## Plan 讨论汇总

### 参与人员
- Frontend Engineer: UI/前端专家
- Backend Engineer: 数据库/API 专家
- Agent Engineer: LangChain/LLM 专家
- QA Engineer: 测试/质量专家

### 主要建议

根据各专家的反馈，我们对优化提案做以下调整：

1. **优先级调整**
   - Phase 1（标准化）- 保持最高优先级 ✅
   - 增加：Phase 0.5 - "配置和环境准备"
   - Phase 2（检索）- 拆分为更小的迭代

2. **风险缓解**
   - Checkpoint 迁移：增加双写策略
   - 缓存一致性：增加版本控制
   - 所有阶段：增加灰度发布

3. **实施建议**
   - 每个 Phase 结束后进行 Review
   - 保留快速回滚机制
   - 文档与代码同步更新

### 最终确认

所有专家一致同意开始执行优化计划。

**执行顺序**:
1. Phase 0.5: 环境准备（新增）
2. Phase 1: 标准化改造
3. Phase 2: 快速优化
4. Phase 3: 缓存层
5. Phase 4: 高级特性（可选）
"""

    return {
        "messages": [AIMessage(content=discussion_summary, name="moderator")],
        "plan_review": PlanReview(
            approved=True,
            suggestions=[
                "增加 Phase 0.5 环境准备",
                "拆分 Phase 2 为更小迭代",
                "所有阶段增加灰度发布"
            ],
            concerns=[
                "Checkpoint 迁移风险",
                "缓存一致性问题"
            ],
            priority_changes=[
                {"phase": "Phase 0.5", "action": "add", "priority": "high"},
                {"phase": "Phase 2", "action": "split", "into": ["2.1", "2.2", "2.3"]}
            ]
        ),
        "progress": 0.1  # 审阅完成 10%
    }


async def execute_task_node(state: TeamState) -> Dict[str, Any]:
    """执行任务节点"""
    agent = state["active_agent"]
    config = state["configs"][agent]

    # 获取当前应该执行的任务
    current_phase = state["current_phase"]

    task_prompt = f"""
你是 {agent}，现在开始执行任务。

## 当前阶段: {current_phase}

## 你的技能

{config.skills}

## 你的指南

{config.guidelines}

## 项目上下文

{config.context}

## 任务

请根据你的专业领域，提供：

1. **实施步骤**: 详细的步骤说明
2. **代码框架**: 核心代码示例
3. **预估工时**: 每个子任务的时间
4. **依赖关系**: 需要什么前置条件
5. **交付物**: 具体产出

请给出专业、可执行的方案。
"""

    return {
        "messages": [AIMessage(content=task_prompt, name=agent)],
        "progress": state["progress"] + 0.2
    }


# =============================================================================
# 路由逻辑
# =============================================================================

def route_agent(state: TeamState) -> str:
    """路由到下一个 Agent"""

    # 阶段定义
    phases = {
        "review": ["frontend_engineer", "backend_engineer", "agent_engineer", "qa_engineer"],
        "discuss": "discuss_plan",
        "execute": ["frontend_engineer", "backend_engineer", "agent_engineer", "qa_engineer"]
    }

    # 判断当前阶段
    if state["plan_review"] is None:
        # 还在审阅阶段
        messages = state["messages"]
        agent_count = len([m for m in messages if isinstance(m, AIMessage)])

        review_agents = phases["review"]
        if agent_count < len(review_agents):
            return review_agents[agent_count]
        else:
            return "discuss_plan"

    elif state["plan_review"] and not state["plan_review"].approved:
        # 讨论结果为不同意，重新审阅
        state["plan_review"] = None  # 重置
        return "review"

    else:
        # 执行任务阶段
        messages = state["messages"]

        # 找到最新的用户消息
        for msg in reversed(messages):
            if isinstance(msg, HumanMessage):
                content = msg.content.lower()

                # 根据关键词路由
                if "ui" in content or "前端" in content:
                    return "frontend_engineer"
                elif "数据库" in content or "后端" in content or "api" in content:
                    return "backend_engineer"
                elif "agent" in content or "langchain" in content or "llm" in content:
                    return "agent_engineer"
                elif "测试" in content or "bug" in content or "qa" in content:
                    return "qa_engineer"

        # 默认顺序
        if state["active_agent"] == "frontend_engineer":
            return "backend_engineer"
        elif state["active_agent"] == "backend_engineer":
            return "agent_engineer"
        elif state["active_agent"] == "agent_engineer":
            return "qa_engineer"
        else:
            return END  # QA 完成后结束


# =============================================================================
# 主程序
# =============================================================================

async def main():
    """主程序"""

    print("=" * 80)
    print("🚀 RAGFlow LangChain Agent 优化团队")
    print("=" * 80)

    # 加载所有配置
    print("\n📂 加载 Agent 配置...")
    configs = load_all_configs()

    for role, config in configs.items():
        print(f"  ✅ {role}: {len(config.skills)} chars, {len(config.guidelines)} chars, {len(config.context)} chars")

    # 创建工作流
    print("\n🔨 构建 Agent Team 工作流...")
    workflow = StateGraph(TeamState)

    # 添加节点
    for agent in configs.keys():
        workflow.add_node(agent, review_plan_node)

    workflow.add_node("discuss_plan", discuss_plan_node)
    workflow.add_node("execute_task", execute_task_node)

    # 设置入口点
    workflow.set_entry_point("frontend_engineer")

    # 添加条件边（简化版）
    for agent in configs.keys():
        workflow.add_conditional_edges(
            agent,
            route_agent,
            {
                "frontend_engineer": "frontend_engineer",
                "backend_engineer": "backend_engineer",
                "agent_engineer": "agent_engineer",
                "qa_engineer": "qa_engineer",
                "discuss_plan": "discuss_plan",
                "execute_task": "execute_task",
                "end": END
            }
        )

    workflow.add_conditional_edges(
        "discuss_plan",
        route_agent,
        {
            "frontend_engineer": "frontend_engineer",
            "backend_engineer": "backend_engineer",
            "agent_engineer": "agent_engineer",
            "qa_engineer": "qa_engineer",
            "execute_task": "execute_task",
            "end": END
        }
    )

    workflow.add_conditional_edges(
        "execute_task",
        route_agent,
        {
            "frontend_engineer": "frontend_engineer",
            "backend_engineer": "backend_engineer",
            "agent_engineer": "agent_engineer",
            "qa_engineer": "qa_engineer",
            "end": END
        }
    )

    # 编译
    checkpointer = MemorySaver()
    app = workflow.compile(checkpointer=checkpointer)

    # 初始状态
    initial_state: TeamState = {
        "messages": [
            SystemMessage(content="你现在是 RAGFlow LangChain Agent 优化团队成员。"),
            HumanMessage(content="""
请各位工程师审阅《RAGFlow LangChain Agent 优化提案》，并基于各自的专业领域提供反馈。

请按照 Frontend → Backend → Agent → QA 的顺序依次审阅。

审阅完成后，我们将汇总意见并讨论执行计划。
            """)
        ],
        "current_phase": "review",
        "active_agent": None,
        "configs": configs,
        "plan_review": None,
        "tasks_assigned": [],
        "progress": 0.0
    }

    config = {
        "configurable": {
            "thread_id": "optimization-review-001"
        }
    }

    print("\n" + "-" * 80)
    print("📋 阶段 1: 审阅优化提案")
    print("-" * 80)

    # 运行审阅阶段
    for i in range(5):  # 4 个 Agent + 1 个讨论
        result = await app.ainvoke(initial_state, config)
        initial_state["messages"] = result["messages"]
        initial_state["active_agent"] = result.get("active_agent")
        initial_state["plan_review"] = result.get("plan_review")
        initial_state["progress"] = result.get("progress", 0.0)

        last_msg = result["messages"][-1]
        print(f"\n[{last_msg.name or 'Unknown'}]")
        print(last_msg.content[:500] + "..." if len(last_msg.content) > 500 else last_msg.content)

        await asyncio.sleep(0.3)

    print("\n" + "=" * 80)
    print("📊 审阅完成")
    print("=" * 80)

    review = initial_state["plan_review"]
    if review:
        print(f"\n✅ 提案是否通过: {review.approved}")
        print(f"\n📝 建议 ({len(review.suggestions)} 项):")
        for i, suggestion in enumerate(review.suggestions, 1):
            print(f"  {i}. {suggestion}")

        print(f"\n⚠️  担忧 ({len(review.concerns)} 项):")
        for i, concern in enumerate(review.concerns, 1):
            print(f"  {i}. {concern}")

        print(f"\n🔄 优先级调整 ({len(review.priority_changes)} 项):")
        for i, change in enumerate(review.priority_changes, 1):
            print(f"  {i}. {change}")

    print("\n" + "=" * 80)
    print("✅ Agent Team 演示完成")
    print("=" * 80)
    print(f"\n📈 最终进度: {initial_state['progress'] * 100:.1f}%")
    print("\n👥 参与专家:")
    for agent in configs.keys():
        print(f"  - {agent}")
    print("\n📂 配置文件位置:")
    for agent in configs.keys():
        print(f"  - agents/{agent}/")
        print(f"    ├── skills.md")
        print(f"    ├── guidelines.md")
        print(f"    └── context.md")


if __name__ == "__main__":
    asyncio.run(main())
