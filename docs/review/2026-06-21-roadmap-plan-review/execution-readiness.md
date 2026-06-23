# Execution Readiness

## Findings

### Blocker — The Roadmap Is Not Yet Executable As A Professional Implementation Plan

The roadmap uses coarse task tables for P0, P1, and P2
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:63-77`, `:113-119`, `:129-142`). The repo plan
convention requires the same plan file to track execution with checklists and logs
(`docs/plans/README.md:20-24`), and the template expects checkbox steps
(`docs/plans/TEMPLATE.md:30-34`).

**Team impact:** engineers cannot safely pick up a task, execute it, and record progress without
first re-planning.

**Correction:** add per-task execution blocks:

```md
### sec-rotate-ragflow-serviceconf
Owner: Security DRI
Reviewer: Release DRI
PR: p0-ragflow-secret-env
Files: ragflow/conf/service_conf.yaml, ragflow/conf/service_conf.yaml.example, scripts/security/preflight-secrets.sh
Tests: tests/security/test_secret_preflight.py
Docs: docs/architecture/ragflow-capability-layer.md
Do not touch: unrelated vendored RAGFlow internals

- Step 1: Write the failing preflight/scan case.
- Step 2: Env-source `secret_key` and service passwords.
- Step 3: Run evidence commands and paste output in the execution log.
- Step 4: Update the rotation checklist with live-rotation status.
```

### Blocker — Ownership And Decision Accountability Are Unclear

The plan owner is `(you) + Claude` (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:6`), while P0
needs owner sign-off (`:7`) and multiple decisions block/re-rank work (`:226-232`).

**Team impact:** no DRI is accountable for secret rotation, branch rewrite scope, exposure decisions,
or final approvals.

**Correction:** replace the owner row and add a decision log:

```md
Owner: Delivery DRI, Security DRI, Release DRI

| Decision | DRI | Due | Default if unanswered | Blocks |
|----------|-----|-----|-----------------------|--------|
| P0b scrub scope | Release DRI | before P0b starts | scrub selected target; archive/delete other leaking refs | P0b |
| Deployment exposure | Infra DRI | before P4 scheduling | treat uncertain surfaces as exposed | P4 |
| `crypt.py` local-mod approval | Security DRI | before P0 exit | P0 blocked for deployment/share | P0 |
```

### High — Phase-As-PR Boundaries Are Too Broad

The roadmap says each phase is one reviewable change set / PR
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:33`). P0 spans gitignore, RAGFlow config,
Supabase config, MinIO, A2A keys, and preflights (`:63-77`), while P0b is a history rewrite
operation (`:84-103`) rather than a normal PR.

**Team impact:** oversized reviews, avoidable conflicts, and unsafe release operations.

**Correction:** split the first phase into smaller PRs plus a runbook:

```md
PR P0-A: gitignore, untrack, examples, no runtime behavior change
PR P0-B: RAGFlow key/service config env-source + preflight
PR P0-C: Supabase defaults, ports, internal secrets + preflight
PR P0-D: A2A key injection and examples
Runbook P0b: history rewrite + protected force-push, not a PR
```

### High — Acceptance Criteria Lack Evidence Commands

Several "Done when" entries depend on prose: "tree-wide grep" (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:60`),
"full sentinel set" (`:101`), "every path-read preceded by confinement" (`:154`), and "policy
references `auth.jwt()`" (`:161`).

**Team impact:** different reviewers can mark the same work done differently.

**Correction:** add evidence commands and expected output:

```md
Evidence:
- Run: python scripts/security/scan_secrets.py --tracked --fail-on-defaults
  Expected: no findings
- Run: pytest tests/security/test_mcp_paths.py::test_rejects_etc_passwd -q
  Expected: 1 passed
```

### High — P0b Rollback And Recovery Are Underspecified

The plan requires `git-filter-repo`, backup clone, history scrub, and force-push
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:48-49`, `:84-103`) but only says the backup is
retained (`:102`).

**Team impact:** a failed rewrite or wrong ref scope could disrupt branch history with no practiced
restore path.

**Correction:** add a P0b rollback section:

```md
Rollback:
- Record `git for-each-ref` before rewrite.
- Create a pre-scrub tag or backup ref for every rewritten branch.
- Keep `/tmp/agents_memory-backup.git` until Release DRI signs off.
- Use `--force-with-lease`, never plain force.
- Restore command: git push origin <backup-ref>:<branch> --force-with-lease
```

### Medium — Review Checkpoints Are Not Defined

The roadmap mentions generated critics (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:11-13`,
`:236-240`) and phase gates (`:35-46`), but not execution-time reviewers or approval evidence.

**Team impact:** security and packaging changes can pass on local assertions without independent
review.

**Correction:** add phase exit gates:

```md
P0 exit: Security DRI + Release DRI approval, scanner/preflight evidence attached.
P1 exit: Packaging reviewer approval, editable install evidence, import smoke evidence.
P2 exit: QA reviewer approval, collect-only and targeted test evidence.
P3 exit: Security reviewer approval, runtime hardening tests attached.
```

### Medium — Parallelization And File-Conflict Ownership Are Missing

The roadmap has a critical path (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:51-53`) and
dependency rules (`:217-224`) but no delegation lanes or conflict map.

**Team impact:** the team may serialize unnecessarily or collide on shared compose/config/preflight
files.

**Correction:** add a delegation matrix:

```md
Lane A Security: P0-B/P0b, conflicts with RAGFlow config and secret preflight.
Lane B Supabase/Infra: P0-C/P3 Supabase tasks, conflicts with compose and `.env.example`.
Lane C Packaging/QA: P1 then P2 collection fixes.
Lane D Runtime hardening: P3 MCP/A2A after P0 evidence gate.
```

### Medium — Phase Counts Are Inconsistent

The overview says P2 has 11 tasks (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:42`) but the
P2 table lists 12 (`:131-142`). P5 says `~17` (`:45`) but the table lists 13 (`:192-204`).

**Team impact:** estimates, staffing, and progress reporting become unreliable.

**Correction:** either update the counts or remove static counts from the phase table.
