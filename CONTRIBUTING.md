# Contributing to agents_memory

Thanks for contributing. This file covers the practical conventions you need to
get a change merged. For the deeper system model, read
[`docs/architecture/`](docs/architecture/) and the rules in
[`CLAUDE.md`](CLAUDE.md) / [`AGENTS.md`](AGENTS.md).

## Bilingual (中文 / English) policy

Code identifiers, file names, and commit messages are **English**; comments,
docstrings, and user-facing docs may be **Chinese or English** — keep any given
file internally consistent and translate it on request.
（代码标识符、文件名、提交信息用英文；注释、文档字符串与面向用户的文档可用中文或英文，单个文件内部保持一致。）

## Development setup

```bash
# Python 3.13. Editable install with dev extras (tests, lint, demo agents).
pip install -e ".[dev]"
```

### Behind a PyPI mirror (proxy / firewalled network)

The project installs from **public PyPI** on purpose — no private or `tuna`
mirror is hard-coded in any committed file. If your local network requires a
mirror, set it via the standard pip environment variable instead of editing any
committed file:

```bash
# Example mirror (replace with your own); takes effect for pip in this shell.
export PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
# Optional, if the mirror host differs from the index host:
# export PIP_TRUSTED_HOST="pypi.tuna.tsinghua.edu.cn"

pip install -e ".[dev]"
```

`PIP_INDEX_URL` is honored by pip automatically; do **not** commit a mirror URL
into `pyproject.toml` or scripts.

## Before you push

There is no hosted CI; `scripts/gate_local.sh` is the gate. Run the fast gate
while iterating, and the full gate before a phase PR merges or a tag is cut:

```bash
bash scripts/gate_local.sh --fast      # every step except the image build
bash scripts/gate_local.sh             # full gate, including the image build
bash scripts/gate_local.sh --only ruff # one step; --no-db skips the DB steps
```

It ends with a `== gate_local summary ==` block (one `PASS`/`FAIL`/`SKIP` line
per step, the commit, and the log directory). Release evidence requires
`mode: full`, `dirty=no`, `result: PASS` and the tagged commit.

Prerequisites:

- `.venv` with `pip install -e ".[dev]"`.
- `psql` and Apple Container (the gate starts and removes a throwaway
  Postgres), or an exported `AGENTS_MEMORY_TEST_QA_DSN` plus the provisioning
  env that `scripts/ci/run_memory_gates.sh` requires.
- Node 20+ for the Workbench JS syntax check.
- Docker with the Compose plugin 2.24.1 or newer for the image step (skipped
  by `--fast`).

Full step list, options and exit codes:
[testing-and-development "Local gate"](docs/architecture/testing-and-development.md#local-gate).

### What the gate runs

The manual equivalent, with throwaway Postgres values (`$C` is the Apple
Container CLI, `$PY` is `.venv/bin/python`, `<floor>` is the coverage floor):

```bash
cd "$(git rev-parse --show-toplevel)"
$C system start
$C run -d --name am-qa-pg -e POSTGRES_USER=ci_superuser -e POSTGRES_PASSWORD=ci_superuser_pw \
  -e POSTGRES_DB=agents_memory_qa -p 127.0.0.1:55432:5432 postgres:16
until $C exec am-qa-pg pg_isready -U ci_superuser -d agents_memory_qa; do sleep 1; done
# throwaway values; never real secrets
export PGHOST=127.0.0.1 PGPORT=55432 AM_MIGRATE_PW=ci_am_migrate_pw AM_APP_PW=ci_am_app_pw
export SUPERUSER_DSN=postgresql://ci_superuser:ci_superuser_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_MIGRATE_DSN=postgresql://am_migrate:ci_am_migrate_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_DSN=postgresql://am_app:ci_am_app_pw@127.0.0.1:55432/agents_memory_qa
export AGENTS_MEMORY_TEST_QA_DSN=$AGENTS_MEMORY_DSN AGENTS_MEMORY_REQUIRE_DB=1
PATH="$WT/.venv/bin:$PATH" bash scripts/ci/run_memory_gates.sh                 # memory-gates step 1
$PY -m pytest -q -m 'not e2e and not ragflow' tests extensions/custom_services/langchain_agent extensions/testing
$PY -m pytest -q -m e2e
env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN -u AGENTS_MEMORY_REQUIRE_DB sh -c '
  .venv/bin/ruff check . && .venv/bin/python scripts/security/scan_secrets.py --tracked --fail-on-defaults &&
  .venv/bin/python -m pytest -p no:cacheprovider --collect-only -q &&
  .venv/bin/python -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow" --cov=extensions --cov-report=term --cov-fail-under=<floor>'
$C stop am-qa-pg && $C rm am-qa-pg
```

### Releases

A release tag needs the full `bash scripts/gate_local.sh` summary block (mode
full, dirty=no, result PASS, commit = the tagged sha) pasted into its
changelog; from 0.2.2 also two acceptance passes. A changelog that says no
tests were run blocks the release. The per-release checklist is the
[release gate record](docs/plans/2026-11-17-github-refresh.md#release-gate-record).

## Conventions

- **Plans → `docs/plans/`**, **reviews → `docs/review/`** (see
  [`docs/plans/README.md`](docs/plans/README.md)).
- **Keep the docs true** — update
  [`docs/architecture/component-status.md`](docs/architecture/component-status.md)
  in the same change that alters architecture.
- **No secrets** in code, docs, or commits. Committed `.env.*` values are
  insecure demos.
- **Vendored trees** (`ragflow/`) are upstream — change them
  minimally, document local mods, and respect their attribution in
  [`NOTICE`](NOTICE).
- **Media is published as GitHub Release assets; only README and caption files
  are tracked.** Demo videos, screenshots, and recordings are attached to a
  release (for example `demo-2026-11-17`) and linked by URL; `.gitignore`
  blocks video files under `docs/` and images under `docs/assets/`. Old blobs
  remain in git history and the repo stays private (no Git LFS adoption). Any future scrub for sharing
  must handle that media in the same pass as the secrets/history work —
  [`docs/issues/2026-09-04-git-history-secrets.md`](docs/issues/2026-09-04-git-history-secrets.md).
