# Contributing to agents-memory

Thanks for contributing. This page covers what you need to get a change merged: setting up
a development machine, running the local gate before you push, and the conventions the
project follows. For how the system is built, read
[`docs/architecture/`](architecture/README.md). The rules for coding agents are in
[`CLAUDE.md`](../CLAUDE.md) and [`AGENTS.md`](../AGENTS.md).

## Language policy

- Code identifiers, file names and commit messages are in English.
- Docs under [`docs/`](index.md) are in English. [`README_zh.md`](README_zh.md) is the
  only Chinese page; it mirrors [`README.md`](../README.md).
- Code comments and docstrings may be in English or Chinese. Keep each file consistent, and
  translate it when someone asks.

How to write a doc that both people and coding agents can follow is described in
[Writing docs](practices/writing-docs.md).

## Development setup

You need Python 3.13. From the repository root, install the project in editable mode with
the development extras (tests, lint and the demo agents):

```bash
pip install -e ".[dev]"
```

### Behind a PyPI mirror

The project installs from public PyPI on purpose. No mirror is hard-coded in any committed
file. If your network needs a mirror, set it with pip's standard environment variable for
your shell instead:

```bash
# Example mirror (replace with your own); takes effect for pip in this shell.
export PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
# Optional, if the mirror host differs from the index host:
# export PIP_TRUSTED_HOST="pypi.tuna.tsinghua.edu.cn"

pip install -e ".[dev]"
```

pip reads `PIP_INDEX_URL` automatically. Do not commit a mirror URL into `pyproject.toml`
or any script.

## Before you push

There is no hosted CI. The script `scripts/gate_local.sh` is the gate: it runs lint, the
secret scan and the test suites on your machine. Run the fast gate while you work, and the
full gate before a phase PR merges or a release tag is cut:

```bash
bash scripts/gate_local.sh --fast      # every step except the image build
bash scripts/gate_local.sh             # full gate, including the image build
bash scripts/gate_local.sh --only ruff # one step; --no-db skips the DB steps
```

Turn on the tracked pre-push hook once per clone. It runs the fast gate and refuses the
push when the gate fails:

```bash
git config core.hooksPath scripts/hooks
```

The steps are `ruff`, `lock`, `secrets`, `collect`, `unit`, `memory-gates`, `platform-db`, `e2e`, `restore`,
`coverage`, `js` and `image`. Every step runs even if an earlier one fails. The output ends
with a `== gate_local summary ==` block: one `PASS`, `FAIL` or `SKIP` line per step, the
commit, and the folder with the logs. Release evidence needs `mode: full`, `dirty=no`,
`result: PASS` and the tagged commit.

What you need on the machine:

- A `.venv` with `pip install -e ".[dev]"`.
- `psql` and a container runtime (`container` or `docker` on `PATH`), so the gate can start
  and remove a throwaway Postgres. Or
  export `AGENTS_MEMORY_TEST_QA_DSN` plus the provisioning settings that
  `scripts/ci/run_memory_gates.sh` requires.
- Node 20+ for the Workbench JavaScript syntax check, and Chromium for Playwright
  (`.venv/bin/python -m playwright install chromium`) for its keyboard walk. Without it the
  `js` step fails; it never skips.
- Docker with the Compose plugin 2.24.1 or newer for the image step (`--fast` skips it).

The full step list, options and exit codes are in
[Testing and development: Local gate](architecture/testing-and-development.md#local-gate).

### What the gate runs

If you want to run the same checks by hand, this is the equivalent. It uses throwaway
Postgres values only, never real secrets. In it, `$C` is the container runtime (`container` or `docker`), `$PY` is
`.venv/bin/python`, and `<floor>` is the coverage floor (`COV_FLOOR` in
`scripts/gate_local.sh`).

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
PATH="$PWD/.venv/bin:$PATH" bash scripts/ci/run_memory_gates.sh                # memory-gates step 1
$PY -m pytest -q -m 'not e2e and not ragflow and not browser' tests agents_memory/platform agents_memory/testing
$PY -m pytest -q -rs -m 'e2e or ragflow'
env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN -u AGENTS_MEMORY_REQUIRE_DB sh -c '
  .venv/bin/ruff check . && .venv/bin/ruff format --check . && uv lock --check &&
  uv export --frozen --extra agent --no-dev --no-emit-project | diff deploy/requirements.platform.lock - &&
  .venv/bin/python scripts/security/scan_secrets.py --tracked --fail-on-defaults &&
  .venv/bin/python -m pytest -p no:cacheprovider --collect-only -q &&
  .venv/bin/python -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow and not browser" --cov=agents_memory --cov-report=term --cov-fail-under=<floor>'
$PY -m pytest -q -m browser tests/test_workbench_keyboard_walk.py   # js step: the keyboard walk
$C stop am-qa-pg && $C rm am-qa-pg
C=$C DRILL_PG_PORT=55434 bash scripts/ci/restore_drill.sh   # restore step: own container, removed on exit
```

The block starts a Postgres 16 container on `127.0.0.1:55432`, runs the memory gates, the
database-backed and end-to-end tests, then lint, the secret scan, the unit tests with
coverage and the Workbench keyboard walk, and finally removes the container.

### Releases

A release tag needs the summary block of a full `bash scripts/gate_local.sh` run pasted
into its changelog: mode full, `dirty=no`, result `PASS`, and the commit equal to the
tagged commit. Since 0.2.2, a release also needs two passing runs in a row of the
[acceptance suite](usage/acceptance.md), within at most three release runs of the tagged
commit ([the release rule](usage/acceptance.md#the-release-rule)). A changelog that says no tests were run
blocks the release. The checklist for each release is the
[release gate record](plans/2026-11-17-github-refresh.md#release-gate-record).

## Conventions

- **Plans and reviews.** Plans go in `docs/plans/` and reviews in `docs/review/`; see
  [`docs/plans/README.md`](plans/README.md).
- **Keep the docs true.** A change that alters the architecture also updates
  [`docs/architecture/component-status.md`](architecture/component-status.md) in the
  same change.
- **No secrets** in code, docs or commits. Committed `.env.*` values are insecure demo
  values. See the [secrets guide](usage/secrets.md).
- **Vendored code.** `ragflow/` is a copy of upstream RAGFlow. Change it as little as
  possible, document every local change, and keep its attribution in [`NOTICE`](../NOTICE).
- **Media lives in GitHub Releases.** Demo videos, screenshots and recordings are attached
  to a release (for example `demo-2026-11-17`) and linked by URL. Only README and caption
  files are tracked. `.gitignore` blocks video files under `docs/` and images under
  `docs/assets/`. Older media is still in git history; the repository stays private and does
  not use Git LFS. If the history is ever scrubbed for sharing, handle that media in the
  same pass as the secrets in history; see
  [the git history issue](issues/2026-09-04-git-history-secrets.md).
