# 2026-11-19 Release-candidate review

**What:** Multirole review of `codex/agents-memory-release-2026-11-17` (`0e8de3a`): 10
reviewers, adversarial verification of 40 High/Critical findings, a completeness critic, and a
live reproduction on a locally built stack (Postgres in Apple Container, native RAGFlow with
dependencies on Docker, platform API and gateway). Report:
[`../review/2026-11-19-release-candidate-review/`](../review/2026-11-19-release-candidate-review/README.md).

**Why:** To check whether the release delivers a safe team-collaboration layer on RAGFlow
before it is used.

**Outcome:** Not pilot-ready (3.9/10). Blocker:
[gateway passthrough issue](../issues/2026-11-19-gateway-ragflow-passthrough.md). Also: the
Workbench tool panel was removed and CI is red (memory gate 9 failed / 589 passed on a real
Postgres).

**Not done:** No code was changed. The report is not committed. The release branch was not
modified. Per-team RAGFlow tenancy was not designed.
