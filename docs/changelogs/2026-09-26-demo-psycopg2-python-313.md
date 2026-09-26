# 2026-09-26 demo agent psycopg2 on Python 3.13

## What changed

`extensions/testing/demo_agent/requirements.demo.txt` pins
`psycopg2-binary==2.9.11`.

## Why

`2.9.9` has no Python 3.13 wheel, so `conda env create` for `agents-demo`
cannot finish on 3.13. `2.9.11` ships 3.13 wheels.

## Verification

PyPI publishes `psycopg2-binary==2.9.11` wheels for CPython 3.13 on macOS
arm64 and Linux x86_64. The debate app reinstall on Python 3.13.15 imported
`psycopg2` 2.9.11 with this same pin.
