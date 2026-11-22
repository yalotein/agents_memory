#!/usr/bin/env python3
"""Render ragflow/conf/local.service_conf.yaml from environment secrets.

Sourced indirectly by scripts/secrets.sh (after it exports secrets.env). This is
the RAGFlow render step of the single-secret-file model (see docs/usage/secrets.md).

WHY THIS EXISTS / THE SHALLOW-MERGE GOTCHA
------------------------------------------
RAGFlow's loader (ragflow/api/utils/configs.py) merges a local override via a
**shallow** top-level dict update: ``global_config.update(local_config)``. So any
top-level section present in local.service_conf.yaml REPLACES the base section
entirely — it is NOT deep-merged. If we emitted only the secret leaf
(e.g. ``mysql: {password: ...}``) RAGFlow would lose ``name/user/host/port`` and
crash at startup (KeyError('name')).

Therefore, for every section we override, we copy the WHOLE base section from
conf/service_conf.yaml and replace only the secret leaf — so the emitted section
is complete and shallow-merge-safe.

Never prints secret values. Always exits 0 (so `source scripts/secrets.sh` never
dies); problems are reported as warnings on stderr.
"""

from __future__ import annotations

import json
import os
import sys

# Simple single-leaf overrides: (top-level section, leaf key, env var, wrap_as_json)
# These copy the whole base section and override exactly one leaf.
_MAPPINGS = [
    ("ragflow", "secret_key", "RAGFLOW_SECRET_KEY", False),
    ("mysql", "password", "MYSQL_PASSWORD", False),
    ("postgres", "password", "RAGFLOW_PG_PASSWORD", False),
    ("minio", "password", "MINIO_PASSWORD", False),
    ("es", "password", "ELASTIC_PASSWORD", False),
    ("os", "password", "OPENSEARCH_PASSWORD", False),
    ("redis", "password", "REDIS_PASSWORD", False),
]

# The user_default_llm section is special: it has THREE overridable leaves, only
# one of which is a secret. Each is (leaf key, env var, wrap_as_json):
#   - api_key  : the secret, JSON-wrapped into RAGFlow's '{"api_key": "<key>"}' form
#   - base_url : NON-secret provider API base URL, written verbatim
#   - factory  : NON-secret RAGFlow provider/factory name, written verbatim
# The whole base section is still copied (shallow-merge-safe) and emitted if ANY
# of the three vars is set & not a placeholder.
_USER_DEFAULT_LLM_SECTION = "user_default_llm"
_USER_DEFAULT_LLM_LEAVES = [
    ("api_key", "RAGFLOW_LLM_API_KEY", True),
    ("base_url", "RAGFLOW_LLM_BASE_URL", False),
    ("factory", "RAGFLOW_LLM_FACTORY", False),
]

_PLACEHOLDER_MARKERS = ("changeme", "your-", "<", "example", "placeholder")
# Non-secret config (base_url / factory) may legitimately contain "example"
# (e.g. a provider domain or test endpoint), so use a narrower marker set for it.
_NONSECRET_PLACEHOLDER_MARKERS = ("changeme", "your-", "<", "placeholder")


def _is_placeholder(value: str | None, *, secret: bool = True) -> bool:
    if not value:
        return True
    low = value.lower()
    markers = _PLACEHOLDER_MARKERS if secret else _NONSECRET_PLACEHOLDER_MARKERS
    return any(m in low for m in markers)


def _env_flag(env: dict, name: str) -> bool:
    return str(env.get(name, "")).strip().lower() in {"1", "true", "yes"}


def _first_set(env: dict, *names: str, secret: bool = True) -> str | None:
    for name in names:
        value = env.get(name)
        if not _is_placeholder(value, secret=secret):
            return value
    return None


def build_native_overrides(env: dict) -> dict:
    """Complete RAGFlow sections for the loopback native install.

    Returned only when RAGFLOW_NATIVE is on. Each section is a full
    replacement, because RAGFlow shallow-merges local.service_conf.yaml.
    Secret values are copied through and never logged.
    """
    if not _env_flag(env, "RAGFLOW_NATIVE"):
        return {}

    out: dict = {}

    pg_password = _first_set(env, "RAGFLOW_PG_PASSWORD")
    if pg_password:
        out["postgres"] = {
            "name": env.get("RAGFLOW_PG_DATABASE") or "postgres",
            "user": env.get("RAGFLOW_PG_USER") or "ragflow",
            "password": pg_password,
            "host": env.get("RAGFLOW_PG_HOST") or "127.0.0.1",
            "port": int(env.get("RAGFLOW_PG_PORT") or "5432"),
            "max_connections": 100,
            "stale_timeout": 30,
        }

    redis_password = _first_set(env, "REDIS_PASSWORD")
    if redis_password:
        host = env.get("RAGFLOW_REDIS_HOST") or "127.0.0.1"
        port = env.get("RAGFLOW_REDIS_PORT") or "6379"
        out["redis"] = {
            "db": int(env.get("RAGFLOW_REDIS_DB") or "1"),
            "username": "",
            "password": redis_password,
            "host": f"{host}:{port}",
        }

    access_key = _first_set(env, "RUSTFS_ACCESS_KEY")
    secret_key = _first_set(env, "RUSTFS_SECRET_KEY")
    if access_key and secret_key:
        out["s3"] = {
            "access_key": access_key,
            "secret_key": secret_key,
            "endpoint_url": env.get("RUSTFS_ENDPOINT") or "http://127.0.0.1:9000",
            "region": "us-east-1",
            "bucket": env.get("RUSTFS_BUCKET") or "ragflow",
            "addressing_style": "path",
            "signature_version": "s3v4",
        }

    es_hosts = env.get("ES_HOSTS") or "http://127.0.0.1:9200"
    if not _is_placeholder(es_hosts, secret=False):
        es_password = ""
        if _env_flag(env, "ES_SECURITY"):
            es_password = _first_set(env, "ELASTIC_PASSWORD") or ""
        out["es"] = {
            "hosts": es_hosts,
            "username": env.get("ES_USERNAME") or "",
            "password": es_password,
        }

    models: dict = {}
    chat_key = _first_set(env, "OPENROUTER_API_KEY", "RAGFLOW_LLM_API_KEY")
    chat_model = _first_set(env, "OPENROUTER_CHAT_MODEL", secret=False)
    if chat_key and chat_model:
        chat_url = env.get("RAGFLOW_LLM_BASE_URL") or "https://openrouter.ai/api/v1"
        models["chat_model"] = {
            "name": chat_model,
            "factory": "OpenRouter",
            "api_key": json.dumps({"api_key": chat_key}),
            "base_url": chat_url,
        }

    dash_key = _first_set(env, "DASHSCOPE_API_KEY")
    dash_url = env.get("DASHSCOPE_BASE_URL") or ""
    if _is_placeholder(dash_url, secret=False):
        dash_url = ""
    if dash_key and dash_url:
        embed_name = _first_set(env, "DASHSCOPE_EMBED_MODEL", secret=False)
        rerank_name = _first_set(env, "DASHSCOPE_RERANK_MODEL", secret=False)
        vision_name = _first_set(env, "DASHSCOPE_VISION_MODEL", secret=False)
        if embed_name:
            models["embedding_model"] = {
                "name": embed_name,
                "factory": "Tongyi-Qianwen",
                "api_key": dash_key,
                "base_url": dash_url,
            }
        if rerank_name:
            models["rerank_model"] = {
                "name": rerank_name,
                "factory": "Tongyi-Qianwen",
                "api_key": dash_key,
                "base_url": dash_url,
            }
        if vision_name:
            models["vision_model"] = {
                "name": vision_name,
                "factory": "Tongyi-Qianwen",
                "api_key": dash_key,
                "base_url": dash_url,
            }

    # RAGFLOW_EMBED_PROVIDER=openrouter picks OpenRouter for embeddings. Rerank stays on
    # DashScope: this RAGFlow tree has no OpenRouter rerank client.
    embed_or = _first_set(env, "OPENROUTER_EMBED_MODEL", secret=False)
    if (
        str(env.get("RAGFLOW_EMBED_PROVIDER", "")).strip().lower() == "openrouter"
        and chat_key
        and embed_or
    ):
        models["embedding_model"] = {
            "name": embed_or,
            "factory": "OpenRouter",
            "api_key": json.dumps({"api_key": chat_key}),
            "base_url": env.get("RAGFLOW_LLM_BASE_URL") or "https://openrouter.ai/api/v1",
        }

    if models:
        llm_section: dict = {"default_models": models}
        if "chat_model" in models:
            llm_section["factory"] = "OpenRouter"
            llm_section["base_url"] = models["chat_model"]["base_url"]
            llm_section["api_key"] = models["chat_model"]["api_key"]
        out["user_default_llm"] = llm_section

    return out


def _repo_root() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(here)  # scripts/ -> repo root


def main() -> int:
    root = _repo_root()
    conf_dir = os.path.join(root, "ragflow", "conf")
    base_path = os.path.join(conf_dir, "service_conf.yaml")
    out_path = os.path.join(conf_dir, "local.service_conf.yaml")

    if not os.path.isdir(conf_dir):
        # RAGFlow not vendored in this checkout; nothing to render.
        return 0

    try:
        import yaml  # noqa: WPS433 (optional dep; only needed when rendering)
    except Exception:
        print("secrets: PyYAML not available; skipping RAGFlow render", file=sys.stderr)
        return 0

    try:
        with open(base_path, encoding="utf-8") as fh:
            base = yaml.safe_load(fh) or {}
    except FileNotFoundError:
        print(f"secrets: {base_path} not found; skipping RAGFlow render", file=sys.stderr)
        return 0
    except Exception as exc:  # malformed base; do not crash the shell
        print(f"secrets: could not parse {base_path}: {exc}", file=sys.stderr)
        return 0

    out: dict = {}
    rendered: list[str] = []
    skipped_missing_base: list[str] = []

    for section, leaf, env_var, wrap_json in _MAPPINGS:
        value = os.environ.get(env_var)
        if _is_placeholder(value):
            continue
        base_section = base.get(section)
        if not isinstance(base_section, dict):
            # No complete base section to inherit -> emitting a leaf-only section
            # would be shallow-merge-unsafe, so skip and tell the operator.
            skipped_missing_base.append(f"{section} ({env_var})")
            continue
        merged = dict(base_section)  # full base section, then override the leaf
        merged[leaf] = json.dumps({"api_key": value}) if wrap_json else value
        out[section] = merged
        rendered.append(section)

    # --- user_default_llm: multi-leaf override (api_key / base_url / factory) ---
    # Collect whichever of the three vars are set & non-placeholder. Emit the
    # WHOLE base section (shallow-merge-safe) overriding each provided leaf, if
    # ANY of them is set. base_url/factory are written verbatim; only api_key is
    # JSON-wrapped. Values are never printed.
    llm_overrides: dict = {}
    for leaf, env_var, wrap_json in _USER_DEFAULT_LLM_LEAVES:
        value = os.environ.get(env_var)
        # api_key is a secret (strict filter); base_url/factory are non-secret
        # config (lenient filter that allows "example" in a URL/name).
        if _is_placeholder(value, secret=wrap_json):
            continue
        llm_overrides[leaf] = json.dumps({"api_key": value}) if wrap_json else value
    if llm_overrides:
        base_section = base.get(_USER_DEFAULT_LLM_SECTION)
        if not isinstance(base_section, dict):
            skipped_missing_base.append(f"{_USER_DEFAULT_LLM_SECTION} ({'/'.join(llm_overrides)})")
        else:
            merged = dict(base_section)  # full base section (keeps default_models)
            merged.update(llm_overrides)  # then override only the provided leaves
            out[_USER_DEFAULT_LLM_SECTION] = merged
            rendered.append(_USER_DEFAULT_LLM_SECTION)

    native = build_native_overrides(os.environ)
    if native:
        # Native sections are complete on their own. Drop the Docker MinIO
        # section so STORAGE_IMPL=AWS_S3 is the only object store described.
        out.pop("minio", None)
        if "minio" in rendered:
            rendered.remove("minio")
        for section, body in native.items():
            out[section] = body
            if section not in rendered:
                rendered.append(section)

    header = (
        "# GENERATED by scripts/secrets.sh from secrets.env — DO NOT EDIT, DO NOT COMMIT.\n"
        "# Each section below is COMPLETE (copied from conf/service_conf.yaml) because\n"
        "# RAGFlow shallow-merges this over the base config (no deep merge).\n"
    )
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(header)
            if out:
                yaml.safe_dump(
                    out, fh, default_flow_style=False, allow_unicode=True, sort_keys=False
                )
    except Exception as exc:
        print(f"secrets: failed to write {out_path}: {exc}", file=sys.stderr)
        return 0

    if rendered:
        print(
            f"secrets: rendered ragflow/conf/local.service_conf.yaml [{', '.join(rendered)}]",
            file=sys.stderr,
        )
    else:
        print(
            "secrets: no RAGFlow secrets set; wrote empty local.service_conf.yaml", file=sys.stderr
        )
    if skipped_missing_base:
        print(
            "secrets: WARNING these RAGFlow sections have no base to inherit and were skipped: "
            + ", ".join(skipped_missing_base),
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
