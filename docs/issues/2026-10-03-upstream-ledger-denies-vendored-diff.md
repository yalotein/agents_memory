# 2026-10-03 — PM-04 — upstream ledger denies vendored diff (High, PM-04)

## Status: RESOLVED 2026-10-03 (Wave 2, lane H)

Fixed same-day: `ragflow/UPSTREAM.md`'s false "None / byte-identical" section replaced with a
per-file ledger of the 8 modified files (+190/-18: MinerU hosted-parser integration,
DashScope/Aliyun model wiring) + 1 new file (`mineru_online.py`), with the rerun verification
command (`git diff --stat -- ragflow/`) and a dated verified stamp. Diff security-scanned: no
credentials in any of the 9 diffs. Changelog:
[`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **ragflow/UPSTREAM.md:17-22 claims local modifications None / byte-identical while git diff ragflow/ shows 8 files +190/-18 (MINERU/DashScope integration) + 1 new file — the next sync may force-overwrite the fixes. Fix: per-file ledger replacing the None section.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


