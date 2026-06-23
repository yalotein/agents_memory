# Architecture & Repository Alignment

## Findings

### Blocker — P0b History-Scrub Topology Is Wrong Or Stale

The roadmap says five independent roots with no shared history and says each branch is a single root
commit (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:86-97`). The architecture branch table also
lists `feature/english-translation-and-project-structure`
(`docs/architecture/repository-layout.md:52-58`), which the roadmap omits.

Local read-only git inspection on 2026-06-21 found shared roots:

```text
origin/copilot/reorganize-repository-structure -> root 53826c8...
origin/sync-ragflow-agent-content              -> root 53826c8...
origin/main                                    -> root 53826c8...
origin/feature/a2a-integration                 -> root 6791505...
origin/feature/english-translation-and-project-structure -> root 6791505...
origin/new-update                              -> root de79aad...
```

**Team impact:** executing P0b as written could leave a leaking remote ref untouched or rewrite/delete
the wrong shared history.

**Correction:** replace the hardcoded topology prose with a live pre-rewrite audit:

```md
Verify ref topology immediately before rewrite. Include every local and remote ref in the
scrub/delete/quarantine decision. Treat refs sharing a root as one rewrite set, or explicitly
archive/delete descendants. Verify only retained rewritten refs, but enumerate every retained remote
ref in the execution log.
```

### High — P4 Conflicts With The Vendored-Code Boundary

The roadmap scopes RAGFlow work to documented local mods only
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:20-24`, `:32`). P4 schedules changes to sandbox,
ExeSQL, crawler, and `code_exec` internals (`:175-179`). The documented local RAGFlow mods currently
do not include those surfaces (`docs/architecture/ragflow-capability-layer.md:66-79`).

**Team impact:** reviewers cannot tell whether P4 is a sanctioned fork patch, an upstream
contribution, or out-of-scope vendored churn.

**Correction:** add a P4 vendored-security exception gate:

```md
P4 requires explicit vendored security exception approval, touched files listed, local modification
documented in `docs/architecture/ragflow-capability-layer.md`, upstream issue/patch path recorded,
and NOTICE updated if required.
```

If that gate is not approved, limit P4 to config/network exposure controls.

### High — A2A Hardening Does Not Name The Live Implementation

The roadmap skips the absent `extensions.a2a.server` package in P2
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:134`), then requires A2A auth/ACL and `/a2a/skills`
consolidation in P3 (`:163-164`). Architecture says the canonical working implementation is
`extensions/testing/demo_agent/main.py`, while most of `extensions/a2a/` is absent
(`docs/architecture/multi-agent-a2a.md:3-12`,
`docs/architecture/component-status.md:28-29`).

**Team impact:** a team could harden a design-only package or add stubs while leaving the runnable
endpoint weak.

**Correction:** rename the P3 task scope to explicitly target
`extensions/testing/demo_agent/main.py`, `config/test_agents.yaml`, and `tests/test_real_a2a.py`. If
the team chooses to create a real `extensions/a2a/server.py`, the task must also flip the architecture
status from design-only to implemented.

### High — Path/Port Cleanup Is Under-Scoped

The roadmap only names `start_all.sh` and `stop_all.sh`
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:118`). Architecture names broader drift:
`tests/test_real_a2a.py`, `configure_timeout.sh`, and executable 8008 assumptions
(`docs/architecture/component-status.md:40-45`).

**Team impact:** the team can complete P1 and still have runnable docs/tests tied to another machine.

**Correction:** broaden P1 to `tool-dehardcode-runtime-paths`, with acceptance across scripts, tests,
and timeout tooling.

### High — The Roadmap Itself Keeps Sensitive Sentinel Literals In Plan Text

Repo guidance says no secrets in plans/docs/commits (`AGENTS.md:35`), while the roadmap includes
specific default-secret sentinel strings in acceptance criteria
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:69`, `:75`).

**Team impact:** future edits can normalize copying sensitive values into more documents.

**Correction:** replace literals in the roadmap with redacted labels and keep exact scanner patterns
in a dedicated scanner config or local-only rotation checklist.

### Medium — Documentation Updates Are Not Acceptance-Gated

Root instructions require updating architecture docs with architecture changes (`AGENTS.md:32`,
`CLAUDE.md:48`), but the roadmap only has a generic outcome note
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:245-247`).

**Team impact:** architecture docs can drift across multi-PR execution.

**Correction:** add phase-level docs tasks:

```md
P1 docs-sync-packaging: README, component-status, repository-layout, agent-services,
testing-and-development, AGENTS/CLAUDE if paths change.
P3 docs-sync-runtime-hardening: multi-agent-a2a and supabase-stack.
P4 docs-sync-ragflow-local-mods: ragflow-capability-layer and NOTICE if required.
```

### Medium — `imp-app-factory-observability` Belongs Behind The Absent Core Gate

The task references `create_app` (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:198`) even though
the orchestrator core is absent (`docs/architecture/component-status.md:26`).

**Team impact:** implementers may manufacture app-factory scaffolding before the real orchestrator
lands.

**Correction:** move the implementation to P6 or rewrite P5 as a docs-only contract task.

