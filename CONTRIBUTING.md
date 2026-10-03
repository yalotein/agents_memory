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

CI installs from **public PyPI** on purpose — no private or `tuna` mirror is
hard-coded in `.github/workflows/ci.yml`. If your local network requires a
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
into `pyproject.toml`, scripts, or the CI workflow.

## Before you push

Run what CI runs, locally:

```bash
ruff check .                                                   # lint (no auto-fix)
python scripts/security/scan_secrets.py --tracked --fail-on-defaults   # secret scan
pytest --collect-only -q tests extensions/testing             # import/collection check
pytest -q tests extensions/testing -m "not e2e"               # unit tests (skip e2e)
```

CI (`.github/workflows/ci.yml`) runs the same steps on `ubuntu-latest` with
Python 3.13, plus a `docker compose` (with `docker-compose` fallback) config
smoke check on `docker-compose.test.yml`.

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
- **Media is not tracked.** Demo videos, screenshots, and recordings are
  **not committed** to this repo — `docs/assets/` and its capture scripts were
  removed from the tree (2026-10-03); the old blobs remain in git history and
  the repo stays private (no Git LFS adoption). Any future scrub for sharing
  must handle that media in the same pass as the secrets/history work —
  [`docs/issues/2026-09-04-git-history-secrets.md`](docs/issues/2026-09-04-git-history-secrets.md).
