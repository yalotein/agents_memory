# agents-memory

The Claude Code skill for the agents-memory MCP server. It tells Claude Code how to use
workspaces, investigations, notes, documents and annotations.

| File | What it is |
| --- | --- |
| [SKILL.md](SKILL.md) | The instructions Claude Code reads. Its list of commands is generated from the verb registry, the single list of operations in `agents_memory/memory/verbs.py`. |
| [memory_client.py](memory_client.py) | A fallback command-line client for hosts without MCP. It talks to the MCP server over stdio and is also generated from `agents_memory/memory/verbs.py`. |
| [test_memory_skill.py](test_memory_skill.py) | Tests that keep the client in step with the verb registry |

Design notes: [`docs/architecture/memory-skill-design.md`](../../../docs/architecture/memory-skill-design.md).
Live selftest: [`scripts/ci/memory_skill_selftest.py`](../../../scripts/ci/memory_skill_selftest.py).
