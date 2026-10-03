# 2026-09-27 MinerU check script

## What changed

`scripts/test_mineru.py` parses MinerU's public demo PDF with
`MINERU_API_TOKEN` and `MINERU_MODEL_VERSION` from `secrets.env`.

## Why

The install guide needs one command that proves the official service without
printing the token.

## Verification

Run it with the `ragflow` conda interpreter. A good run prints `MINERU_OK`.
