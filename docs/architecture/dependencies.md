# Dependency Audit

Status: report-only. This page records a `pip-audit` run, the `anthropic` SDK pin and a bump
recommendation, and the policy that keeps vendored pins frozen for now. **No `pyproject.toml` or
vendored pin was edited to produce this page** — see the freeze note at the bottom.

Owner task: `imp-bump-anthropic-pipaudit` (roadmap Phase P5). Last run: 2026-06-21.

For the original prose findings (single-mirror index, stale RAGFlow pins, Apache-2.0 attribution)
see the production-readiness review at
[`docs/review/2026-06-17-production-readiness/dependencies.md`](../review/2026-06-17-production-readiness/dependencies.md).
This page adds the concrete `pip-audit` evidence and refreshes the `anthropic` recommendation.

---

## 1. pip-audit

`pip-audit` was installed best-effort (`python -m pip install pip-audit` — succeeded,
`pip-audit 2.10.1`) and run as `python -m pip_audit`.

### IMPORTANT caveat — wrong interpreter

The audit ran against the **base Anaconda interpreter** (`/home/frankji/Softwares/anaconda3/bin/python`,
Python 3.13.9), **not** the project's `ragflow` conda env (Python 3.11). That env is **not present on
this machine** (`conda env list` shows no `ragflow`), and the project's own dependencies are not
installed in the base env — notably `anthropic` is **not importable** here
(`ModuleNotFoundError: No module named 'anthropic'`). So:

- The findings below are dominated by **Anaconda base-image packages** (`conda-build`,
  `jupyter-server`, `scrapy`, `jupyterlab`, `nbconvert`, `bokeh`, `streamlit`, …) that are **not
  part of `agents_memory`'s deployed dependency surface**. They reflect the dev machine's base
  interpreter, not the RAGFlow runtime.
- A few hits **do** overlap the project's declared deps (e.g. `cryptography`, `urllib3`, `requests`,
  `protobuf`, `pillow`, `werkzeug`, `flask`, `pydantic-settings`, `gitpython`, `python-dotenv`,
  `aiohttp`), but the **versions audited are the base-env versions, not the pinned RAGFlow
  versions** — so the specific CVE-to-fix-version mapping below is **not authoritative for the
  shipped stack**.

**To get an authoritative result, re-run inside the real runtime**, once it exists locally:

```bash
# in the project's Python 3.11 env (conda env 'ragflow' per the docs), with deps installed:
python -m pip install pip-audit
python -m pip_audit                      # audit installed env
# or, audit the resolved lock without installing:
python -m pip_audit -r ragflow/uv.lock   # if/when a requirements-style export is available
```

### What this run returned (base env, indicative only)

`pip-audit` exited non-zero (vulnerabilities found). Summary of the run:

- **~57 packages** reported at least one advisory; **~131 distinct advisory IDs** (CVE / PYSEC /
  GHSA) across them.
- Highest-count packages (advisories each): `aiohttp` (29), `pyjwt` (12), `nltk` (10), `tornado`
  (8), `jupyter-server` (8), `pillow` (7), `cryptography` (6), `mistune` (5), `jupyterlab` (5),
  `urllib3` (4), `ujson` (4), `pip` (4), `gitpython` (4).
- Representative fixable examples (version `→` first fix version reported):
  - `cryptography 46.0.3` → `46.0.5` (CVE-2026-26007) / `46.0.6`–`48.0.1` (others)
  - `urllib3 2.5.0` → `2.6.0` (CVE-2025-66418, CVE-2025-66471), `2.7.0` (PYSEC-2026-141)
  - `requests 2.32.5` → `2.33.0` (CVE-2026-25645)
  - `werkzeug 3.1.3` → `3.1.4`–`3.1.6` (CVE-2025-66221, CVE-2026-21860, CVE-2026-27199)
  - `flask 3.1.2` → `3.1.3` (CVE-2026-27205)
  - `pillow 9.x`/`10.x` band → multiple (7 advisories)
  - `aiohttp 3.13.2` → `3.13.3`/`3.13.4`/`3.14.x` (many)
  - `protobuf` → 2 advisories; `gitpython 3.1.45` → `3.1.47`
- **Skipped (not on PyPI, could not be audited):** the local editable package itself
  (`agents-memory 0.1.0`) plus Anaconda-only packages (`conda`, `conda-build`, `libmambapy`,
  `menuinst`, `anaconda-*`, …). The editable package being skipped is expected.

> Treat the table above as **dev-machine hygiene signal**, not a release gate for the RAGFlow
> runtime. The numbers will change once the audit runs inside the Python 3.11 `ragflow` env against
> the actual pinned versions in `ragflow/pyproject.toml` / `ragflow/uv.lock`.

---

## 2. `anthropic` SDK pin

| Item | Value |
|---|---|
| Pinned in | `ragflow/pyproject.toml:15` (vendored RAGFlow v0.21.1) — confirmed in `ragflow/uv.lock` |
| Current pin | `anthropic==0.34.1` (hard `==`, released Aug 2024 — ~2 years old) |
| Installed in this env | not installed (`anthropic` not importable here) |
| Latest on PyPI (2026-06-21) | `0.111.0` (`python -m pip index versions anthropic`) |

The pin predates current Claude model IDs and ~2 years of tool-use / streaming / bug-fix releases.
The hard `==` also blocks patch-level pickups.

### Recommendation (do NOT apply yet — see freeze note)

- **Bump `anthropic` to a current release** — `0.111.0` is the latest, or pin to a recent known-good
  minor and **relax to a compatible range** (e.g. `anthropic>=0.111,<0.112` or a tested floor) so
  patches flow without surprise majors.
- **Re-test RAGFlow's Anthropic chat path** after bumping — the SDK had breaking surface changes
  between 0.34 and the 0.1xx line (client construction, message/tool-use shapes, streaming events).
  This is a behavioral change, not a drop-in.
- Because `anthropic` is a **vendored RAGFlow pin**, the edit belongs to the upstream tree and is
  **deferred** under the freeze rule below, not made in this task.

---

## 3. Freeze note — why no pin was edited

This task is **report-only by design**. Per the roadmap's hard dependency rules
([`docs/plans/2026-06-17-fix-and-improve-roadmap.md`](../plans/2026-06-17-fix-and-improve-roadmap.md),
rule #8):

> **Frozen dependency installs until mirror fallback lands.** No `uv lock`, package bump, or vendored
> dependency edit before `imp-pypi-fallback` without explicit Release DRI approval and fresh
> dependency verification.

Consequences for this audit:

- The `anthropic` bump and any other pin changes are **recommendations only**; the vendored
  `ragflow/pyproject.toml` and `ragflow/uv.lock` are **unchanged**.
- The actual bump should land **after** `imp-pypi-fallback` (P5) makes the index PyPI-default with a
  fallback, at which point a fresh `pip-audit` inside the real Python 3.11 `ragflow` env should drive
  the prioritized version bumps (anthropic first, then the overlapping project deps such as
  `cryptography`, `urllib3`, `requests`, `werkzeug`, `pillow`).

---

## Re-run checklist

1. Activate the project's Python 3.11 `ragflow` env with deps installed (so `anthropic` and the
   RAGFlow stack are importable).
2. `python -m pip install pip-audit && python -m pip_audit` — capture against the real versions.
3. Confirm `anthropic`'s latest PyPI version and the RAGFlow Anthropic path's compatibility.
4. Once `imp-pypi-fallback` has landed and the Release DRI approves, apply the prioritized bumps and
   re-verify.
