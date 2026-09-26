# 2026-09-26 demo agent wheels on Python 3.13

## What changed

`extensions/testing/demo_agent/requirements.demo.txt` pins
`psycopg2-binary==2.9.11` and `pydantic==2.11.1`.

## Why

`psycopg2-binary` 2.9.9 has no Python 3.13 wheel. `pydantic` 2.5.3 requires
`pydantic-core` 2.14.6, which also has no 3.13 wheel and fails to compile.
FastAPI 0.109 accepts `pydantic` 2.11.1. Both replacements publish 3.13 wheels.

## Verification

`conda env create -f environment.yml` for `agents-demo` on macOS finished on
Python 3.13.15. The env imported FastAPI, `pydantic` 2.11.1, and `psycopg2`
2.9.11.
