# 2026-11-19 Release rescue plan

**What:** Wrote the plan at
[`../plans/2026-11-19-release-rescue/`](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md).
It has 14 phases and 127 test-first tasks, plus a binding
[interface contract](../plans/2026-11-19-release-rescue/interface-contract.md) and a tracker.

| Phases | Release | Content |
| --- | --- | --- |
| 0-1 | 0.1.1 hotfix | Gateway deny-by-default, live membership checks on HTTP, revocation of removed members' keys, honest CI |
| 2-7 | 0.2.0 | Structure splits, data model, interface v1 (verb registry, error catalog, `/am/v1`, noun-verb CLI, MCP and Skill renames with aliases), task-shaped bilingual UI, ops |
| 8-13 | 0.3.0 | Live acceptance suite, annotations in the RAGFlow viewer, native per-workspace RAGFlow tenants, multiple datasets per workspace, Postgres row-level security, alias removal |

**Coverage:** all 204 ids are mapped to tasks, with 0 deferred and 0 partial: 126 review
findings, 6 reproduction findings and 72 interface-design problems.

**How it was produced:**
- Fix designs for 7 subsystem areas.
- A bilingual i18n design.
- Interface design judgments for 6 surfaces, combined into one contract.
- Overhaul designs for 5 workstreams, each challenged by an adversarial review.
- An architect reconciliation step, phase writers, and two coverage critics.

**Not done:** No code has been executed against the plan. The owner decisions were answered on 2026-11-19 (see below and
the master plan). The plan is not committed.

## 2026-11-20: owner decisions applied

- No CI (D4): new task P1-2b `scripts/gate_local.sh` is the release gate; P1-6 disables the GitHub workflows.
- No Supabase (D7, D21): native accounts in the `agents_memory` schema (P3-10, migration `0014_native_accounts`); later migrations renumbered 0015-0019. Sign-up is invite or admin only. P3-12 provisions any Postgres. GoTrue/JWT code is removed when gateway sessions switch to native login (P5-2).
- Mail (D22): P3-11 adds the mail adapter (`MAIL_BACKEND=resend|smtp|none`) for invites, password reset and magic-link sign-in.
- Plan now has 121 tasks (Phase map and per-file counts match); coverage stays 204/204.
