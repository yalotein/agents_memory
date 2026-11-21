# agents-memory

Claude Code skill for the agents-memory MCP server.

| Path | What it is |
| --- | --- |
| [SKILL.md](SKILL.md) | Skill instructions; the verbs block is generated from the verb registry |
| [memory_client.py](memory_client.py) | Fallback CLI over MCP stdio, generated from `extensions/memory/verbs.py` |
| [test_memory_skill.py](test_memory_skill.py) | Driver tests pinned to the registry |

Design notes: [`docs/architecture/memory-skill-design.md`](../../../docs/architecture/memory-skill-design.md).
Live selftest: [`scripts/ci/memory_skill_selftest.py`](../../../scripts/ci/memory_skill_selftest.py).
