"""
Skill 注册系统

这个模块实现了一个 Skill 注册系统，用于：
1. 定义标准化的 Skill 格式
2. 让新 Agent 能够快速发现和使用可用功能
3. 支持运行时查询和注册

使用方式:
    from extensions.a2a.skills import SkillRegistry, register_skill

    # 定义 Skill
    @register_skill
    async def query_knowledge(query: str, dataset_ids: list = None) -> dict:
        '''查询知识库'''
        # 实现逻辑
        pass

    # 查询所有 Skills
    skills = SkillRegistry.get_all_skills()
"""
import inspect
import logging
from typing import Callable, Dict, List, Optional, Any
from pydantic import BaseModel, Field
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


# ============== Skill 模型 ==============

class SkillParameter(BaseModel):
    """Skill 参数定义"""
    name: str
    type: str
    description: str
    required: bool = True
    default: Any = None
    enum: Optional[List[Any]] = None


class Skill(BaseModel):
    """Skill 定义"""
    name: str
    description: str
    category: str = "general"
    parameters: List[SkillParameter] = []
    returns: str = "dict"
    examples: List[Dict[str, Any]] = []
    agent_id: str = "default"
    version: str = "1.0.0"

    # 运行时信息
    handler: Optional[Callable] = None
    enabled: bool = True

    class Config:
        arbitrary_types_allowed = True


class SkillManifest(BaseModel):
    """Skill 清单"""
    agent_id: str
    agent_name: str
    skills: List[Skill]
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ============== Skill 注册表 ==============

class SkillRegistry:
    """全局 Skill 注册表"""

    _skills: Dict[str, Skill] = {}
    _by_category: Dict[str, List[str]] = {}
    _by_agent: Dict[str, List[str]] = {}

    @classmethod
    def register(cls, skill: Skill) -> bool:
        """注册一个 Skill"""
        if skill.name in cls._skills:
            logger.warning(f"Skill {skill.name} already registered, overwriting")

        cls._skills[skill.name] = skill

        # 按类别索引
        if skill.category not in cls._by_category:
            cls._by_category[skill.category] = []
        if skill.name not in cls._by_category[skill.category]:
            cls._by_category[skill.category].append(skill.name)

        # 按 Agent 索引
        if skill.agent_id not in cls._by_agent:
            cls._by_agent[skill.agent_id] = []
        if skill.name not in cls._by_agent[skill.agent_id]:
            cls._by_agent[skill.agent_id].append(skill.name)

        logger.info(f"Registered skill: {skill.name} (agent={skill.agent_id}, category={skill.category})")
        return True

    @classmethod
    def unregister(cls, name: str) -> bool:
        """注销一个 Skill"""
        if name not in cls._skills:
            return False

        skill = cls._skills[name]

        # 从类别索引移除
        if skill.category in cls._by_category:
            cls._by_category[skill.category] = [
                n for n in cls._by_category[skill.category] if n != name
            ]

        # 从 Agent 索引移除
        if skill.agent_id in cls._by_agent:
            cls._by_agent[skill.agent_id] = [
                n for n in cls._by_agent[skill.agent_id] if n != name
            ]

        del cls._skills[name]
        logger.info(f"Unregistered skill: {name}")
        return True

    @classmethod
    def get(cls, name: str) -> Optional[Skill]:
        """获取 Skill"""
        return cls._skills.get(name)

    @classmethod
    def get_all(cls) -> Dict[str, Skill]:
        """获取所有 Skills"""
        return cls._skills.copy()

    @classmethod
    def get_by_category(cls, category: str) -> List[Skill]:
        """按类别获取 Skills"""
        names = cls._by_category.get(category, [])
        return [cls._skills[name] for name in names if name in cls._skills]

    @classmethod
    def get_by_agent(cls, agent_id: str) -> List[Skill]:
        """按 Agent 获取 Skills"""
        names = cls._by_agent.get(agent_id, [])
        return [cls._skills[name] for name in names if name in cls._skills]

    @classmethod
    def to_manifest(cls, agent_id: str, agent_name: str) -> SkillManifest:
        """生成清单"""
        skills = cls.get_by_agent(agent_id)
        return SkillManifest(
            agent_id=agent_id,
            agent_name=agent_name,
            skills=skills
        )

    @classmethod
    def to_dict(cls) -> Dict[str, Any]:
        """转换为字典（用于 API 响应）"""
        return {
            "total_skills": len(cls._skills),
            "categories": {cat: len(names) for cat, names in cls._by_category.items()},
            "skills": {
                name: {
                    "name": skill.name,
                    "description": skill.description,
                    "category": skill.category,
                    "parameters": [p.model_dump() for p in skill.parameters],
                    "returns": skill.returns,
                    "agent_id": skill.agent_id,
                    "enabled": skill.enabled
                }
                for name, skill in cls._skills.items()
            }
        }


# ============== 装饰器 ==============

def register_skill(
    name: str = None,
    description: str = None,
    category: str = "general",
    agent_id: str = "default"
):
    """Skill 注册装饰器

    用法:
        @register_skill(
            name="query_knowledge",
            description="查询知识库",
            category="knowledge"
        )
        async def query_knowledge(query: str, limit: int = 10) -> dict:
            '''实现'''
            pass
    """
    def decorator(func: Callable) -> Callable:
        # 从函数推断参数
        sig = inspect.signature(func)
        parameters = []

        for param_name, param in sig.parameters.items():
            if param_name == 'self':
                continue

            param_type = "string"
            if param.annotation != inspect.Parameter.empty:
                param_type = str(param.annotation).replace("typing.", "")

            required = param.default == inspect.Parameter.empty
            default = None if required else param.default

            parameters.append(SkillParameter(
                name=param_name,
                type=param_type,
                description=f"Parameter {param_name}",
                required=required,
                default=default
            ))

        # 使用函数名或指定的 name
        skill_name = name or func.__name__
        skill_desc = description or func.__doc__ or f"Skill: {skill_name}"

        skill = Skill(
            name=skill_name,
            description=skill_desc,
            category=category,
            parameters=parameters,
            agent_id=agent_id,
            handler=func
        )

        SkillRegistry.register(skill)
        func._skill = skill  # 绑定 Skill 到函数

        return func

    return decorator


# ============== 规范 A2A 技能清单 (single source of truth) ==============
#
# DEMO_A2A_SKILLS is the canonical, dependency-free description of the A2A
# actions a demo agent exposes via its ``GET /a2a/skills`` endpoint. The demo
# agent (extensions/testing/demo_agent/main.py) imports this list instead of
# hardcoding its own copy, so there is exactly ONE place to edit when the set
# of A2A actions changes. Each entry mirrors the legacy endpoint shape
# (name/description/parameters) to keep the public response stable.
#
# Keep this list in sync with the action dispatch in the demo agent's
# ``/a2a/call`` handler; the drift-guard test asserts the endpoint's skill set
# is a subset of (== or fewer than) the actions actually dispatched.

DEMO_A2A_SKILLS: List[Dict[str, Any]] = [
    {
        "name": "chat",
        "description": "处理聊天消息",
        "parameters": {
            "message": "string (required)",
            "session_id": "string (optional)",
        },
    },
    {
        "name": "ask_opinion",
        "description": "询问对某个问题的看法",
        "parameters": {
            "question": "string (required)",
        },
    },
    {
        "name": "health_check",
        "description": "健康检查",
        "parameters": {},
    },
]


def get_demo_a2a_skills() -> List[Dict[str, Any]]:
    """Return a deep-ish copy of the canonical demo A2A skill list.

    Callers (e.g. the demo agent's ``/a2a/skills`` endpoint) get their own
    copies of the per-skill dicts so mutating a response never corrupts the
    canonical source.
    """
    return [dict(skill) for skill in DEMO_A2A_SKILLS]


def get_demo_a2a_skill_names() -> set:
    """Return the set of canonical demo A2A skill names (for drift guards)."""
    return {skill["name"] for skill in DEMO_A2A_SKILLS}


# ============== 内置 Skills ==========

@register_skill(
    name="health_check",
    description="检查 Agent 健康状态",
    category="system",
    agent_id="default"
)
async def skill_health_check() -> dict:
    """健康检查"""
    return {"status": "healthy"}


@register_skill(
    name="list_agents",
    description="列出所有已知 Agent",
    category="system",
    agent_id="default"
)
async def skill_list_agents() -> dict:
    """列出所有已知 Agent"""
    return {"agents": []}  # 由具体 Agent 实现


@register_skill(
    name="query_knowledge",
    description="查询知识库获取相关信息",
    category="knowledge",
    agent_id="ragflow_agent"
)
async def skill_query_knowledge(query: str, dataset_ids: List[str] = None, limit: int = 5) -> dict:
    """查询知识库"""
    return {
        "query": query,
        "results": [],
        "count": 0
    }


@register_skill(
    name="rag_chat",
    description="使用 RAG 进行对话",
    category="knowledge",
    agent_id="ragflow_agent"
)
async def skill_rag_chat(message: str, session_id: str = None) -> dict:
    """RAG 对话"""
    return {
        "reply": "回复内容",
        "session_id": session_id
    }


@register_skill(
    name="ask_opinion",
    description="询问对某个问题的看法（用于多智能体讨论）",
    category="collaboration",
    agent_id="default"
)
async def skill_ask_opinion(question: str) -> dict:
    """询问看法"""
    return {
        "opinion": "我的看法是..."
    }


@register_skill(
    name="write_plan",
    description="将计划写入文档",
    category="document",
    agent_id="ragflow_agent"
)
async def skill_write_plan(title: str, content: str, tags: List[str] = None) -> dict:
    """写入计划文档"""
    return {
        "path": f"docs/plans/{title}.md",
        "success": True
    }


# ============== FastAPI 集成 ==============

def add_skills_endpoint(app, agent_id: str, agent_name: str):
    """将 Skills 端点添加到 FastAPI 应用

    用法:
        from extensions.a2a.skills import add_skills_endpoint

        add_skills_endpoint(app, "ragflow_agent", "RAGFlow Agent")
    """
    from fastapi import HTTPException

    @app.get("/a2a/skills")
    async def get_skills():
        """获取所有可用 Skills"""
        manifest = SkillRegistry.to_manifest(agent_id, agent_name)
        return manifest.model_dump()

    @app.get("/a2a/skills/{skill_name}")
    async def get_skill(skill_name: str):
        """获取特定 Skill 详情"""
        skill = SkillRegistry.get(skill_name)
        if not skill:
            raise HTTPException(status_code=404, detail=f"Skill not found: {skill_name}")
        return skill.model_dump()

    @app.get("/a2a/skills/category/{category}")
    async def get_skills_by_category(category: str):
        """按类别获取 Skills"""
        skills = SkillRegistry.get_by_category(category)
        return {
            "category": category,
            "skills": [s.model_dump() for s in skills]
        }


# 导出
__all__ = [
    "Skill",
    "SkillParameter",
    "SkillManifest",
    "SkillRegistry",
    "register_skill",
    "add_skills_endpoint",
    "DEMO_A2A_SKILLS",
    "get_demo_a2a_skills",
    "get_demo_a2a_skill_names",
]
