# A2A `skills.py` registry is placeholder scaffolding presented as the A2A layer

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Chose fix (a) demote: `extensions/a2a/skills.py` is deleted; the canonical
`DEMO_A2A_SKILLS` list plus `get_demo_a2a_skills` / `get_demo_a2a_skill_names`
moved to `extensions/testing/a2a_skills_contract.py`, whose module docstring
states test-only status (English-only). `SkillRegistry`, `add_skills_endpoint`,
`register_skill`, the pydantic `Skill*` models, and the six canned built-ins
are gone — verified zero live consumers repo-wide before deletion. Imports
repointed in `demo_agent/main.py` and `test_demo_agent_auth.py`
(TDD red-first: the repointed import failed collection until the new module
existed). Drift guard + full suite pass: `pytest extensions/testing
tests/security -q` — 52 passed, 10 skipped. `extensions/a2a/` now holds only
an empty `__init__.py` + README; the three demo/capability vocabularies remain
unified around the single contract list.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[module-architecture #6](../review/2026-09-04-codespace-review/module-architecture.md),
[feature-implementation](../review/2026-09-04-codespace-review/feature-implementation.md) (Low),
[code-quality #12](../review/2026-09-04-codespace-review/code-quality.md),
[testing-reliability](../review/2026-09-04-codespace-review/testing-reliability.md) (Low:
`SkillRegistry` has no direct unit test).

## What is wrong

`extensions/a2a/skills.py` is a working `SkillRegistry`, but it is scaffolding wearing a
real package's clothes:

- The registry is a **class-level mutable global** (`skills.py:78-83`) with no isolation
  between importing processes.
- The six built-in skills return **canned placeholder data** (e.g. `{"opinion": "我的看法是..."}`,
  `skills.py:302-354`); the only production consumer is the `DEMO_A2A_SKILLS` constant, not
  the registry. `add_skills_endpoint` is never called.
- `Skill.handler` holds a raw `Callable` inside a pydantic model — `model_dump()` embeds a
  function object, so the `GET /a2a/skills/{name}` helper would fail JSON serialization if
  ever mounted (`skills.py:375-381`).
- The advertised skill/capability vocabularies disagree across `DEMO_A2A_SKILLS`,
  `config/test_agents.yaml`, and the demo agent's actual dispatch actions
  ([ai-agent-design F3](../review/2026-09-04-codespace-review/ai-agent-design.md)); only
  the demo-vs-canonical pair is drift-guarded.
- `SkillRegistry` has **no direct unit test**; only the demo-agent drift guard imports a
  helper from it.

## Risk

Low today (nothing production mounts the registry), but an LLM-based agent doing
capability-based routing from these sources would hallucinate a coherent picture that does
not exist, and the module's name/package placement keeps suggesting an A2A layer that is
still 📐 design-only.

## Bounded fix prompt

Either (a) demote: move `skills.py` under `extensions/testing/` (or a `contract/`
subdirectory), mark the module test-only in its docstring, and delete the unused
`add_skills_endpoint` + built-in placeholder skills; or (b) promote: keep it as the
canonical registry, give `Skill` a JSON-safe manifest representation, add a drift-guard
test covering `config/test_agents.yaml` capabilities vs. the demo agent's dispatched
actions, and add direct unit tests for register/unregister/index/manifest.

## Acceptance checks

- One of (a)/(b) is chosen and implemented; the module docstring states which.
- `pytest extensions/a2a` (or the new location) has direct registry unit tests under (b),
  or the module no longer ships placeholder skills under (a).
- The three vocabularies (`DEMO_A2A_SKILLS`, `config/test_agents.yaml`, dispatched
  actions) are either unified or drift-guarded.
