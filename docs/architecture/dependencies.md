# Dependencies and dependency audits

This page explains where the third-party Python dependencies are pinned, how to check them
for known vulnerabilities, and what the last recorded audit found. Read it before you bump a
package or run a security audit.

## Where dependencies are pinned

There are two separate sets of Python dependencies:

- **agents-memory's own code** (`agents_memory/`) declares its dependencies in the root
  `pyproject.toml`. They are listed in
  [Tooling and runtimes](repository-layout.md#tooling-and-runtimes).
- **The vendored RAGFlow engine** (`ragflow/`) declares its own in `ragflow/pyproject.toml`
  and locks them in `ragflow/uv.lock`. It is upstream RAGFlow v0.27.2 and needs Python
  `>=3.13,<3.14`.

Vendored pins follow upstream. Change them only as part of an upstream sync, or as a small
local change recorded in `ragflow/UPSTREAM.md`.

Two facts about the vendored pins are worth knowing today:

- **The `anthropic` SDK** is pinned exactly: `anthropic==0.76.0` (`ragflow/pyproject.toml`,
  line 17; the same version is in `ragflow/uv.lock`). The exact `==` pin blocks patch updates
  until the next upstream sync.
- **The package index** for RAGFlow is the Aliyun mirror
  (`https://mirrors.aliyun.com/pypi/simple`). PyPI is marked `explicit` and is used only for
  `trio`. So a mirror outage still blocks a RAGFlow dependency install. The
  [2026-06-17 production-readiness review](../review/2026-06-17-production-readiness/dependencies.md)
  first raised this single-mirror risk, together with stale RAGFlow pins and Apache-2.0
  attribution.

## How to run an audit

Run the audit inside the environment you actually ship, with its dependencies installed. An
audit of another interpreter only lists that interpreter's packages.

1. Activate a Python 3.13 environment with RAGFlow's dependencies installed, so that
   `anthropic` and the rest of the RAGFlow stack can be imported.
2. Install and run `pip-audit`:

   ```bash
   python -m pip install pip-audit
   python -m pip_audit                      # audit the installed environment
   ```

   `pip-audit` exits non-zero when it finds an advisory and prints each affected package
   with its advisory IDs and the first fixed version.

3. To audit the lock file without installing, `pip-audit` needs a requirements-style file.
   Once you have exported one from `ragflow/uv.lock`, pass it with `-r`:

   ```bash
   python -m pip_audit -r ragflow/uv.lock   # only works with a requirements-style export
   ```

4. Check the latest `anthropic` release (`python -m pip index versions anthropic`) and
   whether RAGFlow's Anthropic chat path still works with it.
5. Apply the bumps you need, then re-run the audit and the tests.

## Last recorded audit (2026-06-21)

This is a dated record. It ran before the 2026-09-26 upstream sync to RAGFlow v0.27.2, which
replaced the vendored pins, so its version numbers are history, not the current state.

**What ran.** `pip-audit 2.10.1`, installed with `python -m pip install pip-audit` and run as
`python -m pip_audit`.

**Why the result is only indicative.** The audit ran against the base Anaconda interpreter
(`$CONDA_PREFIX/bin/python`, Python 3.13.9), not the project's runtime. At the time the
project's conda `ragflow` environment (Python 3.11) did not exist on that machine, and
`anthropic` was not importable (`ModuleNotFoundError: No module named 'anthropic'`). So:

- Most findings were for Anaconda base packages (`conda-build`, `jupyter-server`, `scrapy`,
  `jupyterlab`, `nbconvert`, `bokeh`, `streamlit`, …) that are not part of what agents-memory
  deploys.
- Some packages do overlap the project's dependencies (`cryptography`, `urllib3`, `requests`,
  `protobuf`, `pillow`, `werkzeug`, `flask`, `pydantic-settings`, `gitpython`,
  `python-dotenv`, `aiohttp`), but the audited versions were the base environment's, not the
  pinned RAGFlow versions.

**What it returned.**

- About 57 packages had at least one advisory, with about 131 distinct advisory IDs (CVE,
  PYSEC or GHSA).
- The packages with the most advisories: `aiohttp` (29), `pyjwt` (12), `nltk` (10),
  `tornado` (8), `jupyter-server` (8), `pillow` (7), `cryptography` (6), `mistune` (5),
  `jupyterlab` (5), `urllib3` (4), `ujson` (4), `pip` (4), `gitpython` (4).
- Examples with a fix (installed version → first fixed version):
  - `cryptography 46.0.3` → `46.0.5` (CVE-2026-26007) / `46.0.6`–`48.0.1` (others)
  - `urllib3 2.5.0` → `2.6.0` (CVE-2025-66418, CVE-2025-66471), `2.7.0` (PYSEC-2026-141)
  - `requests 2.32.5` → `2.33.0` (CVE-2026-25645)
  - `werkzeug 3.1.3` → `3.1.4`–`3.1.6` (CVE-2025-66221, CVE-2026-21860, CVE-2026-27199)
  - `flask 3.1.2` → `3.1.3` (CVE-2026-27205)
  - `pillow 9.x`/`10.x` → several fixes (7 advisories)
  - `aiohttp 3.13.2` → `3.13.3`/`3.13.4`/`3.14.x` (many)
  - `protobuf` → 2 advisories; `gitpython 3.1.45` → `3.1.47`
- Skipped because they are not on PyPI: the local editable package (`agents-memory 0.1.0` at
  the time), which is expected, and Anaconda-only packages (`conda`, `conda-build`,
  `libmambapy`, `menuinst`, `anaconda-*`, …).

**The `anthropic` finding at the time.** RAGFlow v0.21.1 pinned `anthropic==0.34.1` (August
2024), while PyPI's latest was `0.111.0`. The audit recommended moving to a current release,
or a compatible range such as `anthropic>=0.111,<0.112`, and re-testing RAGFlow's Anthropic
chat path, because the SDK changed client construction, message and tool-use shapes, and
streaming events between 0.34 and the 0.1xx line. The v0.27.2 sync later moved the pin to
`anthropic==0.76.0`.

**Why nothing was changed then.** The
[2026-06-17 roadmap](../plans/2026-06-17-fix-and-improve-roadmap.md) (rule 8) froze dependency
installs, package bumps and vendored dependency edits until a mirror fallback landed, unless the
release owner approved with fresh verification. So the audit was report-only, and
`ragflow/pyproject.toml` and `ragflow/uv.lock` were left unchanged. It suggested bumping
`anthropic` first, then the overlapping packages (`cryptography`, `urllib3`, `requests`,
`werkzeug`, `pillow`), after a fresh audit inside the real runtime.
