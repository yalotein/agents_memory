# a2a

Agent-to-agent protocol package — **placeholder only**.

The designed A2A layer (`server` / `registry` / `client` / `models`) is not
vendored in this checkout, so this package has no importable modules. The
placeholder `skills.py` that used to live here was removed: its
`SkillRegistry` / `add_skills_endpoint` / built-in canned skills had zero live
consumers (see `docs/issues/2026-09-29-a2a-skills-registry-placeholder.md`).

The canonical demo A2A skill/action list for the test fleet now lives in
[`extensions/testing/a2a_skills_contract.py`](../testing/a2a_skills_contract.py)
(test-only). See [`component-status.md`](../../docs/architecture/component-status.md)
for what is real vs. design-only.

| Path | What it is |
| --- | --- |
| [__init__.py](__init__.py) | Empty package marker (no modules) |
