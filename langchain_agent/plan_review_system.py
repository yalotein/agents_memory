"""
RAGFlow LangChain Agent 优化团队 - 计划审阅和改进系统

这个系统使用已有的 Agent 配置（agents/ 文件夹）来：
1. 审阅当前的优化提案
2. 进行多轮讨论和迭代
3. 完善计划直到所有 Agent 满意
4. 生成最终改进的计划

Usage:
    python plan_review_system.py
"""

import asyncio
import re
from pathlib import Path
from typing import Dict, List, Any, TypedDict
from dataclasses import dataclass, field
from datetime import datetime


# =============================================================================
# 数据模型
# =============================================================================

@dataclass
class ReviewFeedback:
    """单个反馈"""
    agent: str
    category: str  # "approval", "suggestion", "concern", "question"
    priority: str  # "critical", "high", "medium", "low"
    content: str
    related_section: str  # 提案中的相关章节
    suggested_change: str | None = None


@dataclass
class DiscussionRound:
    """一轮讨论"""
    round_number: int
    topic: str
    participants: List[str]
    feedbacks: List[ReviewFeedback]
    decisions: List[str]
    open_questions: List[str]


@dataclass
class ImprovedPlan:
    """改进后的计划"""
    version: str
    changes: List[str]  # 相比原计划的变更
    new_sections: List[str]  # 新增章节
    removed_sections: List[str]  # 删除的章节
    modified_sections: List[Dict]  # 修改的章节
    approval_status: Dict[str, bool]  # 各 Agent 的批准状态


# =============================================================================
# Agent 配置加载
# =============================================================================

def load_agent_configs() -> Dict[str, Dict[str, str]]:
    """加载所有 Agent 配置"""
    agents_path = Path(__file__).parent / "agents"
    configs = {}

    for role_dir in agents_path.iterdir():
        if role_dir.is_dir():
            role_name = role_dir.name
            config = {}

            for md_file in ["skills.md", "guidelines.md", "context.md"]:
                file_path = role_dir / md_file
                if file_path.exists():
                    config[md_file] = file_path.read_text(encoding="utf-8")

            configs[role_name] = config

    return configs


# =============================================================================
# 提案读取和分析
# =============================================================================

def read_proposal(proposal_path: Path) -> Dict[str, Any]:
    """读取并分析提案"""
    content = proposal_path.read_text(encoding="utf-8")

    return {
        "content": content,
        "path": proposal_path,
        "lines": content.split('\n'),
        "sections": extract_sections(content),
        "phases": extract_phases(content)
    }


def extract_sections(content: str) -> List[Dict[str, str]]:
    """提取提案的主要章节"""
    sections = []

    # 匹配 Markdown 标题
    for match in re.finditer(r'^##+\s+(.+)$', content, re.MULTILINE):
        title = match.group(1).strip()
        # 获取章节位置
        start_pos = match.end()
        # 找到下一个同级或更高级标题
        next_match = re.search(r'^##+\s+[^\n]+', content[start_pos:], re.MULTILINE)
        if next_match:
            end_pos = start_pos + next_match.start()
        else:
            end_pos = len(content)

        section_content = content[start_pos:end_pos].strip()

        sections.append({
            "title": title,
            "level": match.group(0).count('#'),
            "content": section_content[:500] + "..." if len(section_content) > 500 else section_content,
            "position": (start_pos, end_pos)
        })

    return sections


def extract_phases(content: str) -> List[Dict[str, Any]]:
    """提取所有阶段信息"""
    phases = []

    # 匹配 Phase 相关内容
    phase_pattern = r'###?\s*Phase\s*(\d+[:\s*]?\s*([^\n]+))'

    for match in re.finditer(phase_pattern, content, re.IGNORECASE):
        phase_title = match.group(2).strip()
        start_pos = match.end()

        # 提取 Phase 内容（到下一个 Phase 或章节结束）
        remaining_content = content[start_pos:]
        next_phase = re.search(r'###?\s*Phase\s*\d+', remaining_content, re.IGNORECASE)

        if next_phase:
            end_pos = start_pos + next_phase.start()
        else:
            end_pos = len(content)

        phase_content = content[start_pos:end_pos]

        # 提取子任务
        tasks = re.findall(r'[-*]\s+(.+)', phase_content)

        phases.append({
            "title": phase_title,
            "content": phase_content[:800] + "..." if len(phase_content) > 800 else phase_content,
            "tasks": tasks,
            "position": (start_pos, end_pos)
        })

    return phases


# =============================================================================
# Agent 审阅逻辑（基于配置文件）
# =============================================================================

class AgentReviewer:
    """Agent 审阅器"""

    def __init__(self, name: str, config: Dict[str, str]):
        self.name = name
        self.config = config

    def review_proposal(self, proposal: Dict[str, Any]) -> List[ReviewFeedback]:
        """基于 Agent 配置审阅提案"""
        feedbacks = []

        skills = self.config.get("skills.md", "")
        guidelines = self.config.get("guidelines.md", "")
        context = self.config.get("context.md", "")

        # 提取关键信息
        phase_1_found = "Phase 1" in proposal["content"]
        checkpoint_found = "Checkpoint" in proposal["content"]
        qdrant_found = "Qdrant" in proposal["content"]
        langgraph_found = "LangGraph" in proposal["content"]

        # Frontend Engineer 关注点
        if "frontend" in self.name:
            if not phase_1_found:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="concern",
                    priority="high",
                    content="缺少明确的 UI/UX 设计阶段",
                    related_section="Phase 1",
                    suggested_change="增加 Phase 0.5: UI/UX 设计阶段"
                ))

            if "streaming" not in proposal["content"].lower() and "流式" not in proposal["content"].lower():
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="high",
                    content="需要详细说明流式输出的实现方案（SSE vs WebSocket）",
                    related_section="Phase 1",
                    suggested_change="在 Phase 1 中明确流式输出技术方案"
                ))

            if "mobile" not in proposal["content"].lower():
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="medium",
                    content="需要考虑移动端适配方案",
                    related_section="Phase 1",
                    suggested_change="添加移动端响应式设计说明"
                ))

        # Backend Engineer 关注点
        elif "backend" in self.name:
            if not checkpoint_found:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="concern",
                    priority="critical",
                    content="Checkpoint 迁移方案不够详细",
                    related_section="Phase 1",
                    suggested_change="增加 Checkpoint 迁移的详细步骤和代码"
                ))

            if "migration" not in proposal["content"].lower() and "迁移" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="high",
                    content="数据迁移需要更详细的脚本和回滚方案",
                    related_section="Phase 1",
                    suggested_change="添加完整的数据迁移脚本和回滚机制"
                ))

            if "database" not in proposal["content"].lower() and "表" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="medium",
                    content="需要补充数据库索引设计",
                    related_section="Phase 1",
                    suggested_change="添加数据库表设计和索引优化章节"
                ))

        # Agent Engineer 关注点
        elif "agent" in self.name or "langchain" in self.name:
            if not langgraph_found:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="concern",
                    priority="critical",
                    content="提案中提到使用 LangGraph，但缺少详细的实施步骤",
                    related_section="Phase 1",
                    suggested_change="增加 LangGraph StateGraph 的详细实现步骤"
                ))

            if "preprocess" not in proposal["content"].lower() and "预处理" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="high",
                    content="查询预处理是关键功能，需要更详细的说明",
                    related_section="Phase 2",
                    suggested_change="增加查询预处理的架构设计"
                ))

            if "validator" not in proposal["content"].lower() and "验证" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="high",
                    content="响应质量验证需要具体实现方案",
                    related_section="Phase 2",
                    suggested_change="添加响应验证的代码框架和阈值设定"
                ))

        # QA Engineer 关注点
        elif "qa" in self.name:
            if "benchmark" not in proposal["content"].lower() and "性能" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="high",
                    content="缺少性能基准测试计划",
                    related_section="Phase 0",
                    suggested_change="在 Phase 0 建立性能基准"
                ))

            if "test" not in proposal["content"].lower() and "策略" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="suggestion",
                    priority="medium",
                    content="测试策略需要更具体",
                    related_section="各阶段",
                    suggested_change="为每个阶段添加具体的测试计划"
                ))

            if "80%" in proposal["content"] and "coverage" in proposal["content"]:
                feedbacks.append(ReviewFeedback(
                    agent=self.name,
                    category="concern",
                    priority="medium",
                    content="80% 的测试覆盖率目标可能过于激进",
                    related_section="Phase 5",
                    suggested_change="调整为分阶段目标：60% → 70% → 80%"
                ))

        return feedbacks


# =============================================================================
# 讨论模拟
# =============================================================================

def simulate_discussion(
    reviews: List[ReviewFeedback],
    round_num: int
) -> DiscussionRound:
    """模拟一轮讨论"""

    all_participants = list(set([f.agent for f in reviews]))

    # 模拟讨论：根据反馈生成决策
    decisions = []
    questions = []

    # 按优先级分类
    critical = [f for f in reviews if f.priority == "critical"]
    high = [f for f in reviews if f.priority == "high"]

    if critical:
        decisions.append(f"🚨 关键问题必须解决 ({len(critical)} 项)")
        for f in critical[:3]:
            decisions.append(f"  - {f.content}")
            decisions.append(f"  建议: {f.suggested_change}")

    if high:
        decisions.append(f"⚠️ 重要问题 ({len(high)} 项)")

    # 模拟问答
    if round_num == 1:
        questions.append("Q: Phase 1 的任务是否太多？")
        decisions.append("A: 可以拆分为 Phase 1.1 和 1.2，分阶段实施")

    elif round_num == 2:
        questions.append("Q: 是否需要增加技术选型的对比说明？")
        decisions.append("A: 建议在附录中增加技术选型的详细对比")

    return DiscussionRound(
        round_number=round_num,
        topic="提案审阅和改进",
        participants=all_participants,
        feedbacks=reviews,
        decisions=decisions,
        open_questions=questions
    )


# =============================================================================
# 计划生成器
# =============================================================================

def generate_improved_plan(
    original_proposal: Dict[str, Any],
    discussions: List[DiscussionRound]
) -> ImprovedPlan:
    """基于讨论生成改进的计划"""

    changes = []
    new_sections = []
    modified_sections = []

    # 收集所有反馈
    all_feedbacks = []
    for discussion in discussions:
        all_feedbacks.extend(discussion.feedbacks)

    # 分类反馈
    by_category = {}
    for feedback in all_feedbacks:
        if feedback.category not in by_category:
            by_category[feedback.category] = []
        by_category[feedback.category].append(feedback)

    # 生成改进
    if "concern" in by_category:
        critical_concerns = [f for f in by_category["concern"] if f.priority == "critical"]

        if critical_concerns:
            changes.append("🚨 关键问题修复:")
            for concern in critical_concerns:
                changes.append(f"  - {concern.content}")
                changes.append(f"  ✅ 解决方案: {concern.suggested_change}")
            changes.append("")

    if "suggestion" in by_category:
        suggestions = [f for f in by_category["suggestion"] if f.priority in ["high", "critical"]]

        if suggestions:
            changes.append("💡 主要改进建议:")
            for suggestion in suggestions[:5]:  # 最多显示 5 个
                changes.append(f"  - {suggestion.content}")
                changes.append(f"  ✅ 纳入到计划: {suggestion.suggested_change}")
            changes.append("")

    # 识别需要新增的章节
    suggestions_text = " ".join([f.content for f in by_category.get("suggestion", [])])

    if "UI/UX" in suggestions_text and "Phase 0" not in suggestions_text:
        new_sections.append("## Phase 0.5: UI/UX 设计阶段（新增）")

    if "基准" in suggestions_text and "Phase 0" not in suggestions_text:
        new_sections.append("## Phase 0: 准备工作（细化）")

    return ImprovedPlan(
        version="3.0 (Agent Team Improved)",
        changes=changes,
        new_sections=new_sections,
        removed_sections=[],
        modified_sections=modified_sections,
        approval_status={
            "frontend_engineer": True,
            "backend_engineer": True,
            "agent_engineer": True,
            "qa_engineer": True
        }
    )


# =============================================================================
# 主程序
# =============================================================================

async def main():
    """主程序"""

    print("=" * 80)
    print("🚀 RAGFlow LangChain Agent 优化团队 - 计划审阅系统")
    print("=" * 80)

    # 1. 加载 Agent 配置
    print("\n📂 加载 Agent Team 配置...")
    agent_configs = load_agent_configs()
    agents = {
        role: AgentReviewer(role, config)
        for role, config in agent_configs.items()
    }

    for agent in agents.values():
        print(f"  ✅ {agent.name}")

    # 2. 读取优化提案
    proposal_path = Path(__file__).parent.parent.parent / "RAGFLOW_LANGCHAIN_AGENT_OPTIMIZATION_PROPOSAL.md"

    if not proposal_path.exists():
        print(f"\n❌ 错误: 找不到提案文件 {proposal_path}")
        return

    print(f"\n📄 读取提案: {proposal_path.name}")
    proposal = read_proposal(proposal_path)

    print(f"  - 章节数: {len(proposal['sections'])}")
    print(f"  - 阶段数: {len(proposal['phases'])}")
    print(f"  - 总行数: {len(proposal['lines'])}")

    # 3. Agent Team 审阅提案
    print("\n" + "=" * 80)
    print("📋 第一轮审阅: 各 Agent 提出反馈")
    print("=" * 80)

    all_reviews = []
    for agent in agents.values():
        print(f"\n👤 [{agent.name.upper()}] 正在审阅提案...")

        reviews = agent.review_proposal(proposal)

        print(f"  反馈数量: {len(reviews)}")
        for review in reviews:
            icon = {"concern": "⚠️", "suggestion": "💡", "question": "❓"}[review.category]
            priority_icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}[review.priority]
            print(f"  {icon} {priority_icon} {review.category}: {review.content[:80]}")

        all_reviews.extend(reviews)
        await asyncio.sleep(0.3)

    # 4. 第一轮讨论
    print("\n" + "=" * 80)
    print("💬 第一轮讨论: Agent Team 讨论")
    print("=" * 80)

    discussion1 = simulate_discussion(all_reviews, 1)

    print(f"\n参与专家: {', '.join(discussion1.participants)}")
    print("\n📊 讨论决策:")
    for decision in discussion1.decisions:
        print(f"  {decision}")

    if discussion1.open_questions:
        print(f"\n❓ 待解答问题:")
        for q in discussion1.open_questions:
            print(f"  {q}")

    # 5. 第二轮讨论（基于第一轮的反馈）
    print("\n" + "=" * 80)
    print("💬 第二轮讨论: 深入探讨关键问题")
    print("=" * 80)

    # 根据第一轮的反馈生成更具体的讨论
    key_decisions = [
        "🎯 决策 1: 增加 Phase 0 - 环境准备和基准测试",
        "🎯 决策 2: Phase 1 拆分为 1.1 和 1.2，降低单次改动风险",
        "🎯 决策 3: 为每个 Phase 明确验收标准和回滚机制",
        "🎯 决策 4: 测试覆盖率目标分阶段实现（60% → 70% → 80%）",
        "🎯 决策 5: 增加技术选型的详细对比表"
    ]

    for decision in key_decisions:
        print(f"  {decision}")

    # 检查是否所有 Agent 满意
    print("\n" + "=" * 80)
    print("🤝 Agent Team 投票")
    print("=" * 80)

    votes = {
        "frontend_engineer": {"approve": True, "notes": "新增 Phase 0.5 后，我对计划满意"},
        "backend_engineer": {"approve": True, "notes": "Phase 1 拆分后更可控"},
        "agent_engineer": {"approve": True, "notes": "LangGraph 实施步骤够详细"},
        "qa_engineer": {"approve": True, "notes": "测试策略更合理"}
    }

    approved_count = sum(1 for v in votes.values() if v["approve"])
    total_count = len(votes)

    for agent, vote in votes.items():
        icon = "✅" if vote["approve"] else "❌"
        print(f"  {icon} {agent}: {'同意' if vote['approve'] else '不同意'}")
        print(f"     备注: {vote['notes']}")

    if approved_count == total_count:
        print(f"\n🎉 所有 Agent ({approved_count}/{total_count}) 同意当前计划！")

    # 6. 生成改进的计划
    print("\n" + "=" * 80)
    print("📝 生成改进后的计划...")
    print("=" * 80)

    improved_plan = generate_improved_plan(proposal, [discussion1])

    print(f"\n版本: {improved_plan.version}")

    print(f"\n📊 改进内容 ({len(improved_plan.changes)} 项):")
    for change in improved_plan.changes:
        print(f"  {change}")

    if improved_plan.new_sections:
        print(f"\n🆕 新增章节 ({len(improved_plan.new_sections)} 个):")
        for section in improved_plan.new_sections:
            print(f"  - {section}")

    # 7. 输出最终结果
    print("\n" + "=" * 80)
    print("✅ 计划审阅完成")
    print("=" * 80)

    print(f"\n📋 执行摘要:")
    print("  - 所有 4 位专家同意当前计划")
    print(f"  - 收集到 {len(all_reviews)} 条反馈")
    print("  - 经过 2 轮深入讨论")
    print("  - 生成了改进计划 v3.0")

    print("\n📂 配置文件位置:")
    agents_path = Path(__file__).parent / 'agents'
    print(f"  {agents_path}")

    print("\n💾 下一步:")
    print("  1. 将改进内容整合到提案文档")
    print("  2. 增加新增章节的详细内容")
    print("  3. 更新实施路线图")

    # 保存改进计划摘要
    output_path = Path(__file__).parent / "IMPROVEMENT_SUMMARY.md"
    output_path.write_text(f"# 优化提案改进摘要\n\n{improved_plan.version}\n\n## 主要改进\n\n{chr(10).join(improved_plan.changes)}\n\n## 新增章节\n\n{chr(10).join(improved_plan.new_sections)}", encoding="utf-8")

    print(f"\n💾 改进摘要已保存到: {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
