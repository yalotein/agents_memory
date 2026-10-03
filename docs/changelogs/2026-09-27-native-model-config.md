# 2026-09-27 One file for native models and MinerU

## What changed

`secrets.env.example` now holds the OpenRouter chat model, the DashScope
workspace base URL and model ids, the MinerU API variables, and the loopback Postgres,
Redis, RustFS, and Elasticsearch endpoints. `RAGFLOW_NATIVE=1` makes
`scripts/secrets.sh` render those sections into
`ragflow/conf/local.service_conf.yaml` and skip MinIO.
`scripts/gen_secrets.sh` appends example keys that an older `secrets.env`
does not have yet.

## Why

Chat, embeddings, rerank, and MinerU were separate knobs, and the old
renderer copied the committed MinIO and Elasticsearch settings.

## Verification

`pytest tests/test_render_native_conf.py` passed: three tests. With the
native switch on, the rendered sections are postgres, redis, s3, es, and
`user_default_llm`, and MinIO is absent.
