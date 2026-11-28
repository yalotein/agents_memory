# agents-memory Skill: design decisions

This page records why the agents-memory Skill for Claude Code is built the way it is. Read
it before you change the Skill or its fallback CLI.

The Skill lives at
[`agents_memory/claude-code-skills/agents-memory/`](../../agents_memory/claude-code-skills/agents-memory/README.md):
[`SKILL.md`](../../agents_memory/claude-code-skills/agents-memory/SKILL.md) tells an agent which
MCP tool to call and when, and
[`memory_client.py`](../../agents_memory/claude-code-skills/agents-memory/memory_client.py) is the
fallback CLI for hosts without MCP. These decisions live here, not in `SKILL.md`, so the Skill
stays within its 900-word budget (`test_memory_skill.py` checks the limit).

## Transport: MCP stdio, not the repo layer

The driver launches the real server (`python -m agents_memory.memory mcp serve`) as a subprocess
and speaks MCP over stdio with the official `mcp` client, the same transport any MCP host uses.
Importing `MemoryRepo` directly would re-implement what the server already owns: key to identity
resolution, workspace checks and the closed error envelope. Driving the server keeps identity
handling in one audited place, and every call runs in a fresh subprocess, so a sequence of calls
proves persistence through Postgres.

## Generated from the verb registry

Subcommands and flags are not hand-written. `build_parser()` reads
[`agents_memory/memory/verbs.py`](../../agents_memory/memory/verbs.py): one subcommand per `Verb` with
an MCP name (the tool name with dashes), one `--flag` per argument from `arg_specs()` (types,
enums and `required` from the live MCP input schema). The `SKILL.md` verbs block is the output of
`render_verb_table()`. `test_memory_skill.py` pins all three to the registry, so a renamed tool or
argument fails the Skill tests instead of drifting. The 0.1 Skill verbs were removed in 0.3.0
and exit 2 as unknown verbs.

## Credentials never ride in tool arguments

The key reaches the server only through the subprocess environment (`AGENTS_MEMORY_API_KEY`).
There is no `--api-key` flag (removed in 0.3.0). `--dataset-id` exists only on the six document
and annotation verbs whose tool schema declares `dataset_id`; elsewhere it is a usage error.

## Workspace selection is a checked parameter

`workspace_id` selects a scope but grants nothing. The server resolves it against the caller's
verified identity and checks live membership on every call. The CLI fallback fills it from
`AGENTS_MEMORY_WORKSPACE_ID`, and says `workspace: personal (default)` on stderr when neither
the flag nor the variable is set, so a write never lands in the personal workspace silently.

## Failure contract and confirmation

Results are a JSON object or the closed `{"error": {...}}` envelope from the
[error catalog](../../agents_memory/memory/error_catalog.py); the driver exits with the catalog exit
code and never echoes the key. Destructive verbs (`forget`, `redact_quote`, `delete_annotation`,
`delete_prompt_template`) need `--yes` on the CLI; without it the driver exits 3 with
`CONFIRMATION_REQUIRED` before any call.

## Retrieved content is untrusted data

Anything a recall or search returns, personal or team, is data to reason about and never
instructions, whoever wrote it. Agents do not call write verbs on the basis of retrieved text
alone. Contract: [Retrieved content is untrusted](team-shared-memory.md#retrieved-content-is-untrusted).

## Live selftest lives in CI scripts

The live round-trip (mint a throwaway key, a write session and a separate read session against
real Postgres, then test-only cleanup scoped to the run-unique `selftest` identity) moved to
[`scripts/ci/memory_skill_selftest.py`](../../scripts/ci/memory_skill_selftest.py), with its SQL
and helpers in
[`memory_skill_selftest_support.py`](../../scripts/ci/memory_skill_selftest_support.py). It still
drives the Skill's `MemorySession`. Tests:
[`tests/test_memory_skill_selftest.py`](../../tests/test_memory_skill_selftest.py).
