# Structure & Style

Part of the [2026-06-17 production-readiness review](README.md) — added as a dedicated pass after the
main review (which covered structure only incidentally via [maintainability.md](maintainability.md)).
**40 findings (14 High, 17 Medium, 9 Low)** across 5 areas, plus a **critique-hardened target layout**.

> **Method:** 5 parallel analyzers (packaging/imports, layout/boundaries, within-file style, tooling
> hygiene, fit-with-RAGFlow) → a synthesized target-layout proposal → **2 adversarial critics**. Both
> critics returned `needs-adjustment` and caught real flaws in the raw proposal (a pre-existing
> Dockerfile build break, a wrong import-rewrite line set, an unnecessary rename, over-bundled
> auto-fixes). The recommendation below is the **hardened** result, not the raw proposal.

These findings overlap with [maintainability.md](maintainability.md) and [doc-config.md](doc-config.md)
(hardcoded paths, the `.env.a2a` key, committed creds) — those aren't re-counted as defects here; this
file is the **holistic structural verdict + a concrete fix plan**.

## Verdict

- **Within-file style: competent, but with no baseline.** Modern Python is used (type hints, pydantic,
  dataclasses, async, clear section banners). But there's **no lint/format config**, two type-hint eras
  coexist (`Optional[X]` vs `X | None`), library modules log via `print()` + emoji banners, a few bare
  `except:`, deprecated APIs (`datetime.utcnow()`, `@app.on_event`), and a bilingual surface with no
  stated policy. All readily fixable — mostly by `ruff`.
- **Package / repo structure: not reasonable as-is.** The *intent* (an `extensions/` layering of a2a /
  custom-services / claude-code-skills / testing) is sound, but the execution is broken at the package
  level. This is the real problem, and it's why the tests and hardening modules can't run.

## The four root problems (everything traces to these)

1. **Nothing is an importable package, and there's no manifest.** Zero `__init__.py`; no root
   `pyproject.toml`; the parent dir `custom-services` is **hyphenated** (can never be a dotted import
   segment). So the present middleware is forced to import under the bare name `langchain_agent` via a
   machine-specific `PYTHONPATH` hack in `start_all.sh`, while tests use the conflicting
   `extensions.a2a.*` root — **two mutually exclusive import roots in the same test suite** (PKG-1/2/3,
   TOOL-1/2). This is why `pytest` from repo root resolves neither.
2. **The `langchain_agent` name is overloaded** — the *present* hardening modules vs. the *absent*
   orchestrator core that `error_handlers.py` imports (`supabase_memory`, `ragflow_mcp`) (PKG-4).
3. **The canonical A2A server is misfiled.** The only runnable agent is
   `extensions/testing/demo_agent/main.py` (under *testing/*), while `extensions/a2a/` holds only an
   **unwired** `skills.py` and the modules the tests import (`server`/`registry`/`models`/`client`)
   don't exist (STRUCT-1/2, FIT-04/05).
4. **No tooling floor.** No lint/format/pytest config, no dependency manifest for our own code, and
   `.env.a2a` (a dev API key) is tracked (STY-01, TOOL-3/4/5).

## Findings by area

### Packaging & imports — 5 High, 1 Med, 1 Low
- **PKG-1 (H)** two conflicting import roots in the same suite — neither package importable.
- **PKG-2 (H)** no `__init__.py` + no manifest → nothing is a package; imports "work" only by pytest rootdir accident.
- **PKG-3 (H)** `extensions/custom-services` hyphen → forces the bare `langchain_agent` import root. *(the load-bearing fix)*
- **PKG-4 (H)** `langchain_agent` name collides (present hardening vs absent core).
- **PKG-5 (H)** `start_all.sh:103` hardcodes a foreign absolute `PYTHONPATH` and `pip install -e .` against a non-existent manifest.
- **PKG-6 (M)** tests split across `tests/` and `extensions/testing/` with no `conftest.py`.
- **PKG-7 (L)** `__main__` demo blocks use bare `from tracing import …` that shadow the package layout.

### Directory layout & boundaries — 2 High, 4 Med
- **STRUCT-1 (H)** real A2A server misfiled as `testing/demo_agent`.
- **STRUCT-2 (H)** `extensions/a2a/` is a stub: orphaned `skills.py`, and the imported package doesn't exist.
- **STRUCT-3/4 (M)** broken/undocumented test-tree split; hardening modules under a non-importable parent.
- **STRUCT-5 (M)** `.env.a2a` points at `agents.yaml` while config/compose use `test_agents.yaml` — mutually inconsistent.
- **STRUCT-6 (M)** `scripts/` mixes machine-specific orchestration with portable utilities; foreign home dir hardcoded.

### Within-file style & idioms — 2 High, 6 Med, 3 Low
- **STY-01 (H)** no lint/format baseline anywhere. **STY-04 (H)** hardcoded secrets/creds in source (`setup_provisioning.py:15-19`, `supabase_login.py:14-15`).
- **STY-02 (M)** two type-hint eras coexist. **STY-03 (M)** bare `except:` (`auto_commit.py:54`, `interactive_test.py:224/245/271`). **STY-05 (M)** hardcoded a previous developer's machine-specific paths report paths. **STY-06 (M)** no bilingual-language convention (Chinese docstrings, hardcoded Chinese replies). **STY-07 (M)** library code logs via `print()`/emoji. **STY-08 (M)** deprecated `datetime.utcnow()` / `@app.on_event`.
- **STY-09 (L)** `str = None` instead of `str | None = None`. **STY-10 (L)** naming/dead-code nits (`class span` lowercase, unused `e`, `skipif(True)`, stale co-author). **STY-11 (L)** pervasive function-local imports.

### Tooling & config hygiene — 4 High, 2 Med, 1 Low
- **TOOL-1 (H)** no root `pyproject.toml` → not installable. **TOOL-2 (H)** tests un-collectable (undeclared pythonpath). **TOOL-3 (H)** `.env.a2a` tracked with a dev API key. **TOOL-4 (H)** no dependency manifest for our non-demo code.
- **TOOL-5 (M)** no linter/formatter/pre-commit. **TOOL-6 (M)** three overlapping init-SQL files with no documented relationship. **TOOL-7 (L)** `docker-compose.test.yml` duplicates the 3 agent blocks verbatim.

### Fit with RAGFlow conventions — 1 High, 4 Med, 4 Low
- **FIT (H)** three import roots for our code; module "home" is ambiguous vs RAGFlow's clean package layout.
- **FIT (M)** no `__init__.py` despite intra-package imports; **hand-rolled `SkillRegistry` duplicates RAGFlow's existing tool/component registry** (`ragflow/agent/tools/base.py`) instead of extending it; the real server reimplements `/a2a/skills` inline ignoring `skills.py`; tests import non-existent A2A modules.
- **FIT (L)** no Apache license header (RAGFlow puts one on every file); mixed Chinese/English; config diverges from RAGFlow's `conf/*.yaml`; no manifest/tooling unlike RAGFlow's `pyproject.toml`.

## ⚠ New issue this pass surfaced — the test image can't build

Independent of any restructure, the critics verified a **pre-existing build break**: in
`extensions/testing/demo_agent/Dockerfile`, `COPY requirements.demo.txt .` and `COPY demo_agent/ .`
resolve against build context `.` = **repo root** (`docker-compose.test.yml` `context: .`), but those
files live under `extensions/testing/demo_agent/`. So `docker compose -f docker-compose.test.yml build`
**cannot succeed as written** — which means the A2A test fleet ([multi-agent-a2a](../../architecture/multi-agent-a2a.md))
has never actually built from a clean checkout. Fix the `COPY` paths (or set `build.context` to the
agent dir) regardless of whether you do any restructure. **Severity: High (correctness).**

## Recommended fix — tiered & critique-hardened

The adversarial pass **trimmed the raw proposal**: it deferred a rename, demoted a cosmetic move, split
the auto-fix pass, corrected an import-rewrite line set, and rejected creating stub modules. Net: the
**Tier 1** set below fixes all four root problems with near-zero churn.

### Tier 1 — do now (minimal, near-zero risk)

1. **Add one root `pyproject.toml`** (packaging + deps + tool config) and the missing `__init__.py`
   files (`extensions/`, `extensions/a2a/`, `extensions/custom_services/`,
   `extensions/custom_services/langchain_agent/`, `extensions/testing/`, `tests/`). Makes the repo
   `pip install -e .[dev]`-installable and anchors lint/test config.
2. **`git mv extensions/custom-services → extensions/custom_services`** (underscore). This single rename
   is the load-bearing importability fix — the present modules become
   `extensions.custom_services.langchain_agent.*` via the repo-root import root, ending the bare-name
   `PYTHONPATH` hack.
3. **Run `ruff check --fix . && ruff format .` as one isolated commit** for the *safe* mechanical fixes
   only: bare-`except` → `except Exception`, `datetime.utcnow()` → `datetime.now(timezone.utc)`, import
   sorting, line length, typing modernization. (Hand-review the non-mechanical ones separately — see Tier 2.)
4. **De-hardcode & de-secret:** derive `REPO_ROOT` via `git rev-parse --show-toplevel` in
   `start_all.sh`/`stop_all.sh`; move `setup_provisioning.py:15-19` / `supabase_login.py:14-15` creds to
   `os.getenv`; fix `test_real_a2a.py:394/408` report paths to `Path(__file__).parent`. Rename
   `.env.a2a` → `.env.a2a.example`, `git rm --cached .env.a2a`, add `.env.a2a` to `.gitignore`, and fix
   its `agents.yaml` → `test_agents.yaml` references.
5. **Fix the Dockerfile build break** (above) and verify with
   `docker compose -f docker-compose.test.yml build agent-alpha`.
6. **Make the test suite collectable:** in `pyproject` set `[tool.pytest.ini_options]`
   `pythonpath=['.']`, `testpaths=['tests','extensions/testing']`, `asyncio_mode='auto'`,
   `markers=['e2e: requires running docker fleet']`. Rewrite the **`unified_cache`** imports in
   `test_vector_benchmark.py` (**lines 414, 462, 550, 658 only**) to
   `extensions.custom_services.langchain_agent.unified_cache`; **leave** the `vector_cache_v2` lines
   (166/195/244/344/509/608/623) pointing at the absent orchestrator core with a comment. For
   `test_a2a_integration.py`, add a top-level `pytest.importorskip('extensions.a2a.server')` (do **not**
   fabricate stub modules). Mark `tests/test_real_a2a.py` `@pytest.mark.e2e`.

### Tier 1 target tree (our code only; vendored trees untouched)

```
agents_memory/
├── pyproject.toml                # NEW — packaging + deps + [tool.ruff] + [tool.pytest.ini_options]
├── .gitignore                    # + .env.a2a
├── .env.a2a.example              # was .env.a2a (git rm --cached the real one)
├── config/test_agents.yaml
├── extensions/
│   ├── __init__.py               # NEW
│   ├── a2a/
│   │   ├── __init__.py           # NEW
│   │   └── skills.py             # wire into the agent OR retire (pick one — see Tier 2)
│   ├── custom_services/          # RENAMED from custom-services/  ← the load-bearing fix
│   │   ├── __init__.py           # NEW
│   │   └── langchain_agent/      # name kept (rename deferred — see Tier 2)
│   │       ├── __init__.py       # NEW
│   │       └── {unified_cache,rate_limit,tracing,error_handlers}.py
│   ├── claude-code-skills/auto_commit.py   # unchanged (not imported; hyphen harmless)
│   └── testing/
│       ├── __init__.py           # NEW
│       ├── demo_agent/           # stays here in Tier 1 (Dockerfile fixed in place)
│       └── test_{a2a_integration,vector_benchmark}.py
├── scripts/  …                   # de-hardcoded; creds via os.getenv
└── tests/__init__.py + test_real_a2a.py   # @pytest.mark.e2e
# orchestrator core stays design-only at ragflow/langchain_agent/ (per CLAUDE.md/AGENTS.md/overview.md)
```

### Tooling baseline (the one `pyproject.toml`)

- `[project]` `requires-python=">=3.11"`; `dependencies` = only the packages grep-confirmed in the
  present 22 files (`fastapi, uvicorn[standard], httpx, pydantic, pyyaml, python-dotenv` — add `redis`
  only if/when code that imports it lands); `optional-dependencies.dev = [pytest, pytest-asyncio, ruff]`.
- `[tool.setuptools.packages.find]` rooted at repo root including `extensions*`, `tests*`.
- `[tool.ruff]` `line-length=100`, `target-version="py311"`, `lint.select=["E","F","I","UP","B","SIM"]`,
  per-file-ignore `E501` for test dirs (long bilingual log strings). **Ruff only — no black/isort/flake8.**
- `[tool.pytest.ini_options]` as in step 6.

### Tier 2 — optional / deferred (do later, or skip)

- **Defer `langchain_agent` → `agent_hardening` rename.** After the `custom_services` rename the modules
  are already importable; the name collision is *harmless while the orchestrator core is absent*. Revisit
  only if/when `ragflow/langchain_agent/` is actually populated. (Avoids a med-risk import rewrite now.)
- **Demote the `demo_agent` → `extensions/a2a/agent/` move to optional/cosmetic.** The server runs fine
  where it is; moving it touches the 3 duplicated compose blocks + the Postgres `sql` init mount and the
  Dockerfile, and would force a cross-package container import that won't resolve in the slim image
  (which ships only the agent dir, no `pip install -e .`). If you do it: first collapse the 3 agent
  blocks with a YAML anchor, repoint the `sql` mount, and keep `main.py` self-contained (don't import
  `extensions.a2a.skills` at container runtime).
- **Resolve the `/a2a/skills` duplication** by either wiring `add_skills_endpoint` in (host/dev only) or
  deleting `skills.py`'s endpoint helpers — don't keep both divergent lists.
- **Hand-review style nits** ruff won't safely auto-fix: `class span` → `SpanContext` (external callers),
  `str = None` → `str | None = None`. **Document a one-line bilingual policy** (identifiers/log-keys/
  API strings in English; Chinese docstrings/comments OK; no bulk translation).

### Guardrails — do NOT (flagged as over-engineering for a 22-file repo)

`src/` layout · per-subpackage `pyproject` · monorepo tooling · `mypy`/`pyright-strict` · `pre-commit`/
`tox` · `black`+`isort`+`flake8` (ruff covers it) · bulk Chinese→English translation · forcibly merging
the two test trees (markers suffice) · creating stub modules for the absent A2A package · touching
vendored `ragflow/` or `supabase-project/` · relocating the orchestrator core out of `ragflow/langchain_agent/`.
(One assessment's "delete committed `.pyc`" suggestion was verified **wrong** — `__pycache__/` is already
gitignored and nothing is tracked.)
