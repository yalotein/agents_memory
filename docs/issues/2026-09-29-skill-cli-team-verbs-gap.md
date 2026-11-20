# Skill CLI has no team-discovery verb (`list-my-teams`) — four-surface parity gap

**Recorded:** 2026-09-29 · **Observed during:** real-user scenario acceptance gate
([`../changelogs/2026-09-29-real-user-acceptance.md`](../changelogs/2026-09-29-real-user-acceptance.md))

## Status: RESOLVED 2026-09-29 (lane A of [`../plans/2026-09-29-close-2026-09-29-gaps.md`](../plans/2026-09-29-close-2026-09-29-gaps.md))

**RESOLVED 2026-09-29.** `list-my-teams` landed in
the Skill's `memory_client.py` (then in the old `memory/` skill folder, now
`extensions/claude-code-skills/agents-memory/`) (`_VERBS` entry +
argparse subparser, last position mirroring the MCP server's tool-#20
ordering) with SKILL.md documenting it under the two-key pattern and a
`selftest` step (live **SELFTEST: PASS, 23/23 steps**);
`scripts/ci/realuser/scenario_team.py` team-discovery leg switched to
`skill_cli("list-my-teams")` with the same assertion — full real-user gate
re-run live **86/86 passed, residue 0**; `pytest
extensions/claude-code-skills` 26 passed; ruff clean. Evidence:
[`../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md`](../changelogs/2026-09-29-gap-closure-skill-teams-corpus-retention.md).
Body below kept for the record.

## What is wrong

The Claude-Code skill client (`memory_client.py`, then in the old `memory/` skill folder)
wraps all 16 personal-memory MCP tools but has **no verb for team discovery**:
the MCP tool `list_my_teams` (registered last, tool #20, since 2026-09-28) is not
in the `_VERBS` table (`memory_client.py:226-262`) and has no SKILL.md section.

Evidence from the acceptance gate: `scripts/ci/realuser/scenario_team.py` drives
alex's team discovery through a raw MCP `list_my_teams` call inside an
`mcp_session` block (with an in-code comment noting the skill verb is missing),
while every other team leg uses a documented surface (HTTP invite flow,
`am recall --team --cross-scope`, skill/CLI memory verbs). So an agent following
SKILL.md cannot discover its teams without dropping to MCP plumbing — exactly
the gap the four-surface parity matrix tracks.

## Risk

Team discovery is the entry point of the two-key pattern documented in SKILL.md
(an agent holds a personal key plus one team key per team). Without a skill
verb, the documented flow is incomplete on the skill surface: agents either
hard-code team ids or bypass the skill driver, which erodes the "the skill is a
full-parity driver of the MCP server" claim recorded in
[`../architecture/four-surface-parity.md`](../architecture/four-surface-parity.md).

## Proposed fix (repo convention: bounded, surgical)

1. Add `list-my-teams` to `_VERBS` in `memory_client.py` mapping to the MCP tool
   `list_my_teams` (no extra args beyond `--api-key`), plus its argparse
   subparser, following the existing verb shape.
2. Document it in `SKILL.md` under "Team memory (the two-key pattern)": discover
   your teams with `list-my-teams` before selecting per-call keys.
3. Extend the skill `selftest` with a `list-my-teams` step (empty list for the
   throwaway identity is a fine assertion).

## Acceptance checks

- `memory_client.py selftest` still passes end-to-end (all steps, zero residue).
- `scripts/ci/realuser/scenario_team.py`: switch the MCP `list_my_teams` leg to
  the skill CLI (`skill_cli("list-my-teams", api_key=alex_team_key)`) and keep
  the same assertion (alex's team listed with his member role) — the gate stays
  86/86 live with residue 0.
- `ruff check extensions/claude-code-skills scripts/ci` clean; SKILL.md verb
  list updated; parity matrix row flipped from gap to ✅.

## Why recorded, not fixed now

The acceptance gate (T7) is docs-only by contract — no code changes allowed in
that lane — and the skill client is shared surface the lead integrates. The gap
does not block any scenario (MCP `list_my_teams` works and is what the gate
asserts today); it is a parity/completeness follow-up.
