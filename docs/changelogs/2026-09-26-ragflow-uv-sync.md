# 2026-09-26 RAGFlow conda env uses uv

## What changed

`ragflow/environment.yml` creates Python 3.13 only. It no longer runs
`pip install -e .`.

## Why

pip does not apply the `attrs>=23.2.0` override in `pyproject.toml`, so
`conda env create` cannot solve moodlepy against trio. `uv sync --frozen`
installs the lock into the conda env. A following
`uv pip install -e . --no-deps` installs the RAGFlow tree itself. `uv sync`
alone left that tree out of the env when metadata was checked from another
directory.

## Verification

On macOS and on `yalotein-remote`, the `ragflow` conda env is Python 3.13.15.
From `/tmp`, `importlib.metadata.version("ragflow")` is `0.27.2`.
