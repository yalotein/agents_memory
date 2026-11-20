# 2026-11-20 Interface contract 0.2.0

Release changelog for 0.2.0, the first release of the
[interface contract](../plans/2026-11-19-release-rescue/interface-contract.md) without a
release-candidate suffix. It is also the Phase 6 changelog of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-6-ops-release.md)). Operators upgrading
from 0.1.x follow [upgrading to 0.2.0](../usage/upgrading-to-0.2.md).

> **Behavior changes:** removing a member revokes their pinned keys; retention keeps documents
> unless `document_retention_days` is set, and a run is a dry run unless confirmed; sign-in
> uses native accounts with invite-only sign-up, and sessions mint no keys; team delete
> archives the team and the next retention run purges it. Old names keep working through
> 0.2.x and are removed in 0.3.0.

## What shipped, phase by phase

- **Phase 0, isolation (0.1.1):** the gateway denies RAGFlow routes outside the workspace
  allowlist (403), every platform route checks live membership, and removing a member revokes
  their team keys (0011). [Changelog](2026-11-19-gateway-deny-by-default.md).
- **Phase 1, local gate (0.1.2):** hosted CI retired; `bash scripts/gate_local.sh` is the
  gate, and skipped database suites fail it. [Changelog](2026-11-19-ci-green-and-test-honesty.md).
- **Phase 2, structure:** the large modules split under 500 lines as pure moves, with one
  membership check. [Exit record](2026-11-20-rescue-p2.md).
- **Phase 3, domain and data (0.1.3):** datasets bound by id (0012), memory projections moved
  to a hidden dataset, Postgres-owned annotations, safe retention, team archive (0013), and
  native accounts with invite-only sign-up and a mail adapter (0014).
  [Changelog](2026-11-20-0.1.3-domain-data.md).
- **Phase 4, interface v1 (0.2.0-rc1):** one verb registry drives MCP, `/am/v1`, the `am`
  CLI and the Skill; one bilingual error catalog; 26 MCP tools with 12 hidden aliases.
  [Changelog](2026-11-20-interface-v1-rc1.md).
- **Phase 5, human surfaces (0.2.0-rc2):** gateway sessions in Postgres (0015) that never mint
  keys, six bilingual Workbench task screens, one guide, and the RAGFlow workspace chip.
  [Changelog](2026-11-20-human-surfaces.md).

## Phase 6, ops and release

| Task | Commit | Change |
|---|---|---|
| P6-1 | `b021400` | every compose variable is listed in `secrets.env.example`; the mail variables reach the platform service only |
| P6-2 | `47a831e` | `platform_deploy.py check` and `up` stop on Compose below 2.20 or a broken `MAIL_BACKEND`; `check --native` verifies the built UI |
| P6-3 | `269e547` | vendored RAGFlow ships `docker/.env.example`; every published port binds `${RAGFLOW_BIND_HOST:-127.0.0.1}`; `platform_deploy.py ragflow-env` renders a 0600 `.env` |
| P6-4 | `46d250b` | native RAGFlow creates its RSA key on start; operator registration without OTP is documented |
| P6-5 | `5f45daa` | `ragflow/UPSTREAM.md` ledgers every local modification, and each modified file carries a notice (Apache-2.0 4(b)) |
| P6-6 | `58a964d` | the compose `retention` service (profile `ops`) enforces every team with a policy, archived teams included; `platform_deploy.py retention` prints one JSON summary |
| P6-7 | `4199dcd` | memory tools over authenticated streamable HTTP at `/am/v1/mcp/` (bearer only; a cookie never becomes an MCP credential) |
| P6-8 | `d40bd1f` | one credential-free gateway decision log line per request; separate short and streaming client pools |
| P6-9 | `7ef2a8c` | first-owner onboarding (`platform_deploy.py create-user`), team-workspace quick start, runnable README tier (a) |
| P6-10 | `ff229a6` | demo media moved to the `demo-2026-11-17` release assets; `.gitignore` blocks video under `docs/` |
| P6-11 | this entry | version `0.2.0` in `pyproject.toml` and `uv.lock`, [upgrade notes](../usage/upgrading-to-0.2.md), and the `### 0.2.0` block in the [release gate record](../plans/2026-11-17-github-refresh.md#release-gate-record) |
| review | `6d9837c`, `31e3165`, `66d5932`, `1ed13e4` | the gate fails on a coverage shortfall even with exit 0; RAGFlow logout also revokes the `ams_` session token; a docs `am` line parses; per-browser rate limits behind the gateway (`X-Forwarded-For` from `AGENT_TRUSTED_PROXIES` only) |

## Release gate

The gate record is the `### 0.2.0` block of
[`docs/plans/2026-11-17-github-refresh.md`](../plans/2026-11-17-github-refresh.md#020). It
holds the full `scripts/gate_local.sh` summary for the commit to be tagged, the Phase 6 exit
checks, and the owner boxes. The Phase 6 exit run created a local annotated tag `v0.2.0`
(not pushed; evidence in [Rescue Phase 6 closed](2026-11-20-rescue-p6.md)); after ticking the
boxes the owner re-creates or confirms it on that commit and pushes it.

## Not in this release

Aliases are removed in 0.3.0. Two consecutive acceptance-suite passes per tag start with
0.2.2 (owner decision 18).
