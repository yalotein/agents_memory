# 2026-09-26 Python 3.13 is the runtime

## What changed

CI installs and tests on Python 3.13. The README quick start asks for Python
3.13.

## Why

The app and vendored RAGFlow v0.27.2 require 3.13. The workflow was still
setting up 3.11.

## Verification

The Mac RAGFlow API and task executor are the `ragflow` conda interpreter,
Python 3.13.15. `/v1/system/healthz` reports database, document engine,
Redis, storage, and status ok.
