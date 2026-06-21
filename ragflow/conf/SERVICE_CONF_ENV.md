# `service_conf.yaml` secrets — required values & injection

This document lists the secret values that **must** be set in
[`service_conf.yaml`](./service_conf.yaml) before RAGFlow will run securely, and
explains why they cannot simply be `${ENV_VAR}` placeholders in *this* file.

## TL;DR

- The committed `service_conf.yaml` no longer contains working credentials. Every
  secret is an obviously-fake `CHANGEME-...` placeholder.
- **All previously committed literals are COMPROMISED.** Rotate them at the source
  service (MySQL/MinIO/Elasticsearch/OpenSearch/Redis) and pick a fresh
  `secret_key`. Do not reuse the old values.
- You must inject real values before running (see "How to inject" below).

## Why this file is not `${VAR}`-templated

RAGFlow has **two** config paths:

1. **Docker path:** `docker/entrypoint.sh` renders
   `docker/service_conf.yaml.template` (which *does* use `${VAR:-default}`
   placeholders) into `conf/service_conf.yaml` at container start, substituting
   environment variables. So in Docker, set the env vars below and let the
   entrypoint render the file.

2. **Direct path (this file):** `api/utils/configs.py` -> `read_config()` ->
   `api/utils/file_utils.py:load_yaml_conf()` loads `conf/service_conf.yaml`
   **verbatim** with `ruamel.yaml(typ="safe")`. It performs **no** `${VAR}`
   expansion. This repo's `service_conf.yaml` is a standalone non-Docker dev
   config (localhost hosts, custom ports), read straight by Python.

> **Blocker / nuance:** Because the direct loader does not expand `${VAR}`,
> putting `${MYSQL_PASSWORD}` into this file would make RAGFlow use the literal
> string `${MYSQL_PASSWORD}` as the password. Therefore secrets here are
> fake `CHANGEME` placeholders that require **runtime injection** (edit the file,
> generate it from the template, or template it via your own deploy tooling).
> There is no in-file env-substitution for the non-Docker path.

## Required secrets

| Key in `service_conf.yaml` | Purpose | Matching template env var (Docker path) |
|---|---|---|
| `ragflow.secret_key` | Signs user/session tokens. A known value is **forgeable** (anyone with it can mint valid tokens). | _(template auto-generates if unset)_ |
| `mysql.password`      | MySQL/metadata DB password (`mysql.user` = `root`). | `MYSQL_PASSWORD` |
| `minio.password`      | MinIO object-store secret key (`minio.user` = `rag_flow`). | `MINIO_PASSWORD` |
| `es.password`         | Elasticsearch password (`es.username` = `elastic`). | `ELASTIC_PASSWORD` |
| `os.password`         | OpenSearch password (`os.username` = `admin`). | `OPENSEARCH_PASSWORD` |
| `redis.password`      | Redis password. | `REDIS_PASSWORD` |

> Note: `user_default_llm.api_key` is already a non-secret placeholder
> (`YOUR_OPENROUTER_API_KEY`); set it to a real OpenRouter key (or remove the
> block) if you use the default-LLM feature. Treat any LLM API key as a secret.

## How to inject

> **Preferred (repo single-file model):** keep these secrets in the repo-root `secrets.env`
> (`RAGFLOW_SECRET_KEY`, `MYSQL_PASSWORD`, `MINIO_PASSWORD`, `ELASTIC_PASSWORD`,
> `OPENSEARCH_PASSWORD`, `REDIS_PASSWORD`, `RAGFLOW_LLM_API_KEY`) and run
> `source scripts/secrets.sh`. It renders the git-ignored `conf/local.service_conf.yaml` from those
> vars (wrapping the LLM key into the `{"api_key": "..."}` form) — no hand-editing needed. See
> [`../../SECRETS.md`](../../SECRETS.md). The manual options below still work.

Pick one:

- **Edit in place (dev):** replace each `CHANGEME-...` with the real value. Do not
  commit the result.
- **Generate `secret_key`:**
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```
- **Docker / template-driven:** set the env vars in the right-hand column (e.g.
  in `docker/.env`) and let `docker/entrypoint.sh` render
  `service_conf.yaml.template`. Do not also hand-edit the generated file.
- **Local override:** RAGFlow also reads `conf/local.service_conf.yaml` if present
  (see `read_config()`), which is merged over the global config. You can keep
  real secrets there (git-ignored) instead of editing this file.

## Rotation checklist (post-leak)

1. Change the password on each backing service: MySQL, MinIO, Elasticsearch,
   OpenSearch, Redis.
2. Generate a brand-new `secret_key` (this invalidates existing tokens — expected).
3. Rotate the OpenRouter / LLM API key if one was ever committed.
4. Update the injected config (env vars or `local.service_conf.yaml`) with the new
   values; never put live values back into the committed `service_conf.yaml`.
