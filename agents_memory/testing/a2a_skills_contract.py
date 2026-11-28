"""
Canonical A2A skill/action contract for the TEST fleet (test-only module).

This module is part of ``agents_memory/testing/`` and exists ONLY to support the
demo agent and its tests. It is not the A2A protocol layer: the designed
``extensions/a2a/{server,registry,client,models}`` package remains absent from
this checkout, and the placeholder ``SkillRegistry`` scaffolding that used to
live in ``extensions/a2a/skills.py`` was deleted for having zero live consumers
(see docs/issues/2026-09-29-a2a-skills-registry-placeholder.md).

What remains here is the single source of truth for the A2A actions a demo
agent exposes via its ``GET /a2a/skills`` endpoint:

- ``DEMO_A2A_SKILLS`` — the canonical, dependency-free description of the demo
  A2A actions. The demo agent (``agents_memory/testing/demo_agent/main.py``)
  imports this list instead of hardcoding its own copy, so there is exactly
  ONE place to edit when the set of A2A actions changes. Each entry mirrors
  the legacy endpoint shape (name/description/parameters) to keep the public
  response stable.
- ``get_demo_a2a_skills()`` — copy-returning accessor for endpoint responses.
- ``get_demo_a2a_skill_names()`` — name set for the drift-guard test.

Keep this list in sync with the action dispatch in the demo agent's
``/a2a/call`` handler; the drift-guard test asserts the endpoint's skill set
is a subset of (== or fewer than) the actions actually dispatched.
"""

from typing import Any

DEMO_A2A_SKILLS: list[dict[str, Any]] = [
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
        "name": "ask_peer",
        "description": "代表调用方再调用另一个 Agent (agent-initiated chain)",
        "parameters": {
            "target": "string (required)",
            "action": "string (required)",
            "params": "object (optional)",
        },
    },
    {
        "name": "health_check",
        "description": "健康检查",
        "parameters": {},
    },
]


def get_demo_a2a_skills() -> list[dict[str, Any]]:
    """Return a deep-ish copy of the canonical demo A2A skill list.

    Callers (e.g. the demo agent's ``/a2a/skills`` endpoint) get their own
    copies of the per-skill dicts so mutating a response never corrupts the
    canonical source.
    """
    return [dict(skill) for skill in DEMO_A2A_SKILLS]


def get_demo_a2a_skill_names() -> set:
    """Return the set of canonical demo A2A skill names (for drift guards)."""
    return {skill["name"] for skill in DEMO_A2A_SKILLS}


__all__ = [
    "DEMO_A2A_SKILLS",
    "get_demo_a2a_skill_names",
    "get_demo_a2a_skills",
]
