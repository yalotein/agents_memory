# 2026-09-27 DashScope check script

## What changed

`scripts/test_dashscope.py` calls the embedding, rerank, and vision models
named in `secrets.env`. The example model ids are `qwen3.7-text-embedding`,
`qwen3.7-text-rerank`, and `qwen3.8-flash`.

## Why

The install guide needs one command that proves those three calls without
printing the API key.

## Verification

Run it with the `ragflow` conda interpreter. A good run prints `EMBED_OK`,
`RERANK_OK`, and `VISION_OK`.
