# 2026-09-27 — Personal-memory scenario audit + English-only docs sweep

**Status:** done (2026-09-27)
**Owner:** kimi-code
**Depends on:** [`2026-09-27-ragflow-shared-memory-audit.md`](2026-09-27-ragflow-shared-memory-audit.md) (done)

## Scope

Sequencing decision (user, 2026-09-27): audit **personal agent memory first**; team-shared
memory design waits until personal memory is proven sufficient.

1. **English-only docs sweep.** All docs leading up to the review must be strictly English.
   Scan `docs/` (and any other prose we touched) for non-English content; fix prose to
   English (exact quotes excepted, per AGENTS.md).
2. **Personal-memory scenario evaluation.** Evaluate whether the current product design
   (memory wedge: investigations/findings/ruled-out/provenance + general memories + recall
   compression + MCP/CLI surfaces + RAGFlow corpus layer) meets the needs of three personas:
   - **Software engineer** — multiple GitHub repos; code investigation, decisions, cross-repo context.
   - **General office worker** — documents, PPTs, reports; drafting, status tracking, reuse.
   - **Industry specialist (pharma)** — online research reports, scientific literature,
     internal PPTs/meeting notes; evidence-heavy conclusions with citation discipline.
3. Produce a scenario-fit doc under `docs/architecture/` + gap list; file issues for
   deferred gaps; changelog; close plan.

## Execution log

- [x] Plan opened; board updated.
- [x] English sweep done: 6 legacy Chinese files translated in place (translation note added);
      final CJK scan clean except 3 exact-quote hits + the `中文文档` README label (allowed).
- [x] 3 scenario evaluations complete (swarm: engineer / office / pharma).
- [x] Synthesis doc: [`../architecture/personal-memory-scenarios.md`](../architecture/personal-memory-scenarios.md);
      indexes updated (architecture + issues READMEs).
- [x] Issue filed: [`../issues/2026-09-27-personal-memory-scenario-gaps.md`](../issues/2026-09-27-personal-memory-scenario-gaps.md);
      changelog: [`../changelogs/2026-09-27-personal-memory-scenario-audit.md`](../changelogs/2026-09-27-personal-memory-scenario-audit.md);
      plan closed.

## Outcome

Personal memory is **not yet sufficient** across the three scenarios, but the investigation
core loop is real and the top gaps are wedge-local and small (redaction of citation quotes
unreachable — a documented promise; mock `search_corpus` lacks a `degraded` flag; no MCP
investigation discovery; no time/delta or cross-scope recall). File-ingest into memory is the
one platform-level blocker (already tracked). Sequencing recommendation: land the wedge-local
fixes 1–4 in the issue file, then revisit team/shared-memory design.
