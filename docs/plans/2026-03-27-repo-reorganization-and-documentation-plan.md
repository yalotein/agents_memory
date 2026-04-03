# Repository Reorganization And Documentation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Reorganize `ragflow_agent` incrementally for stronger modular boundaries, clearer ownership, and a maintainable documentation system without breaking active development.

**Architecture:** Use a safety-first, strangler-style migration: codify boundaries first, add compatibility shims, then move structure lane-by-lane. Keep behavior stable by separating "move" PRs from "logic" PRs and enforcing dependency direction in CI before hard cuts.

**Tech Stack:** Python (uv, pytest, ruff), TypeScript/React (Umi, ESLint), Docker/Helm, Markdown docs, CI checks.
---

## Assumption / 假设
- EN: Since no migration posture was selected yet, this plan defaults to **Safety-first**.
- 中文：由于尚未收到迁移姿态选择，本计划默认采用**安全优先**方案。

## Scope And Success / 范围与成功标准
- In scope: structure, boundaries, docs taxonomy, test topology, ops consistency.
- Out of scope: product feature changes, data model redesign, UI redesign.
- Success: boundary violations trend down, docs centralized, legacy duplicates reduced, critical secrets/ops issues resolved, CI stable at each gate.

### Task 1: Establish Reorg Governance Baseline

**Files:**
- Create: `docs/plans/2026-03-27-repo-reorganization-and-documentation-plan.md`
- Modify: `AGENTS.md`
- Modify: `.github/` CI workflow files that run lint/tests (exact file names discovered in implementation)

**Step 1: Add dependency direction contract**
- EN/CN: Define allowed dependency matrix by module (`common`, `deepdoc`, `rag`, `agent`, `api`, `web`)；按模块建立依赖硬约束。

**Step 2: Add CI report-only boundary check**
Run: `python -m pip install import-linter && lint-imports --config .importlinter`
Expected: report generated; initially non-blocking.

**Step 3: Add docs ownership policy to root guide**
Run: `rg "WHERE TO LOOK|CONVENTIONS" AGENTS.md`
Expected: ownership + update-trigger rules are present.

**Step 4: Validate no behavior change**
Run: `pytest test/testcases/ --level=p1 --client-type=http`
Expected: PASS (or only pre-existing failures documented).

### Task 2: Fix Critical Security and Ops Hygiene First

**Files:**
- Modify: `docker/service_conf.yaml.template`
- Modify: `scripts/run_mvp_test.sh`
- Modify: `supabase-project/.gitignore`
- Modify: `sandbox/docker-compose.yml`
- Modify: `docker/launch_backend_service.sh`

**Step 1: Secret closure (removal + incident response)**
- EN/CN: Replace literal API keys with env vars and complete key revocation/rotation log with owner+timestamp；删除硬编码密钥并完成密钥轮换闭环。

**Step 2: Align MinIO and sandbox port conventions**
Run: `rg "9002|EXECUTOR_PORT|SANDBOX_EXECUTOR_MANAGER_PORT" docker sandbox`
Expected: consistent canonical values.

**Step 3: Add env-file hygiene guardrails**
Run: `git status --short`
Expected: `.env.old` no longer tracked; ignore rules in place.

**Step 4: Smoke verify scripts and discovery safety**
Run: `bash docker/launch_backend_service.sh --help || true && pytest --collect-only test/`
Expected: no shell syntax/runtime errors and collection completes without import-time secret failures.

### Task 3: Documentation Taxonomy Consolidation

**Files:**
- Create: `docs/README.md`
- Create: `docs/adr/000-template.md`
- Create: `docs/runbooks/_template.md`
- Create: `docs/modules/README.md`
- Create: `docs/operations/README.md`
- Modify: `docs/_category_.json` and related category indexes
- Move: `explaination/*.md` -> `docs/develop/api-internals/`
- Move: `knowledge/doc/*.md` -> `docs/develop/knowledge-subsystem/`

**Step 1: Build the five-pillar taxonomy (ADR/Runbooks/Modules/Guides/Plans)**
- EN/CN: Create taxonomy skeleton + index pages；建立统一文档分层与导航。

**Step 2: Migrate scattered docs with redirect mapping table**
Run: `rg --files docs | wc -l`
Expected: docs inventory increases while root-level ad-hoc docs decrease.

**Step 3: Add maintenance triggers per doc type**
Run: `rg "Last Verified|Owner|Status" docs -g "*.md"`
Expected: templates include ownership and freshness metadata.

**Step 4: Validate links**
Run: `rg "\]\(\.\./|\]\(/" docs -g "*.md"`
Expected: no broken relative references detected during review.

### Task 4: Backend Boundary Untangling (Incremental)

**Files:**
- Create: `infra/` package for pure cross-cutting utilities
- Modify: `api/utils/api_utils.py`
- Modify: `api/utils/file_utils.py`
- Modify: `rag/settings.py`
- Modify: `deepdoc/vision/*.py`
- Modify: `graphrag/utils.py`

**Step 1: Extract pure utilities from `api/utils` to `infra/`**
- EN/CN: Move `timeout`, project path helpers, id/hash helpers to `infra/` with compatibility re-exports；通用能力下沉并保留兼容导出。

**Step 2: Migrate imports in dependent modules**
Run: `rg "from api\.utils|import api\.utils" rag deepdoc graphrag agent -g "*.py"`
Expected: count drops after each PR.

**Step 3: Add enum/core type neutralization**
- EN/CN: Move shared enums (`LLMType`, parser/task enums) to neutral core module；将跨域枚举从 `api.db` 解耦。

**Step 4: Gate with regression tests**
Run: `pytest test/testcases/ --level=p2 --client-type=http`
Expected: PASS with no new regressions.

### Task 5: Frontend Domain Normalization

**Files:**
- Modify: `web/src/routes.ts`
- Modify: `web/src/hooks/*`
- Modify: `web/src/services/*`
- Modify: `web/src/utils/request.ts`
- Modify: `web/src/utils/next-request.ts`
- Create: shared chunk-viewer module under `web/src/components/` (path decided during implementation)

**Step 1: Define canonical route families and deprecation map**
- EN/CN: Mark `next-*` routes as canonical and keep compatibility redirects；明确新旧路径主次并保留回滚能力。

**Step 2: Consolidate duplicate hooks/services clients**
Run: `rg "-hooks\.ts|use-.*-request" web/src/hooks -g "*.ts*"`
Expected: one canonical hook per domain.

**Step 3: Complete HTTP client migration**
Run: `rg "from '@/utils/request'" web/src -g "*.ts*"`
Expected: direct legacy imports trend to zero.

**Step 4: Extract triplicated chunk-viewer components**
Run: `rg "chunk-card|document-preview" web/src/pages -g "*.ts*"`
Expected: page-local duplicates replaced by shared component usage.

### Task 6: Test Topology Cleanup and Alignment (baseline before Task 4/5 refactors)

**Files:**
- Modify: `test/testcases/`
- Modify: `sdk/python/test/`
- Modify: `langchain_agent/tests/`
- Modify: `mcp/client/` test entrypoints
- Modify: `sandbox/tests/`

**Step 1: Remove duplicated SDK test trees and unify fixture ownership**
- EN/CN: Make root `test/testcases` canonical and keep SDK-only contract tests in `sdk/python/test`；统一测试主干，避免复制分叉。

**Step 2: Standardize async test style for langchain_agent**
Run: `rg "asyncio\.run|@pytest\.mark\.asyncio" langchain_agent/tests -g "*.py"`
Expected: consistent pytest-asyncio style.

**Step 3: Move ad-hoc test artifacts to archive/scratch**
Run: `rg --files test | rg "debug|quick|analysis|conclusion|diagnosis"`
Expected: operational docs moved to planned archive location.

**Step 4: Verify matrix**
Run: `pytest test/testcases/ --level=p2 --client-type=http && pytest sdk/python/test/ -q`
Expected: pass or documented pre-existing failures only.

### Task 7: Physical Reorganization (Only After Gates Pass)

**Files:**
- Move: typo or legacy dirs (`intergrations`, `explaination`) with compatibility notes
- Move: selected oversized modules into subpackages (e.g., mcp server split, api db model split)
- Create: shim modules for import compatibility

**Step 1: Perform move-only PRs with no logic edits**
Run: `git diff --stat`
Expected: mostly renames/moves.

**Step 2: Keep compatibility shims for 1-2 release cycles**
- EN/CN: Old import paths re-export new modules with deprecation comments；旧路径通过 shim 平滑过渡。

**Step 3: Final hardening**
Run: `pre-commit run -a`
Expected: PASS.

## Phase Gates / 阶段闸门
- Gate A: Security+env corrections merged, exposed keys revoked, and `pytest --collect-only test/` passes.
- Gate B: Docs taxonomy live with index and templates.
- Gate C: Backend dependency inversion count reduced by >=40%.
- Gate D: Frontend canonical routing and client migration complete.
- Gate E: Move-only PRs merged with compatibility shims.

## Risk Controls / 风险控制
- Each phase behind feature branch + rollback tag.
- No mixed move+logic PRs.
- Require architecture review for boundary exceptions.
- Keep a weekly migration dashboard: dependency violations, duplicate paths, test pass rate, doc freshness.

## Handoff
Plan complete and saved to `docs/plans/2026-03-27-repo-reorganization-and-documentation-plan.md`.
Execution options: Subagent-Driven (this session) or Parallel Session (separate) using `superpowers:executing-plans`.
