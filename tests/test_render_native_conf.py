"""The native secrets renderer builds complete RAGFlow sections and hides MinIO."""

import importlib.util
from pathlib import Path


def _renderer():
    path = Path(__file__).resolve().parents[1] / "scripts" / "render_ragflow_conf.py"
    spec = importlib.util.spec_from_file_location("render_ragflow_conf", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_native_overrides_cover_services_and_both_providers():
    mod = _renderer()
    env = {
        "RAGFLOW_NATIVE": "1",
        "RAGFLOW_PG_PASSWORD": "pg-secret",
        "REDIS_PASSWORD": "redis-secret",
        "RUSTFS_ACCESS_KEY": "RAGFLOW",
        "RUSTFS_SECRET_KEY": "rust-secret",
        "RAGFLOW_LLM_API_KEY": "or-secret",
        "OPENROUTER_CHAT_MODEL": "anthropic/claude-sonnet-4.5",
        "DASHSCOPE_API_KEY": "ds-secret",
        "DASHSCOPE_BASE_URL": "https://ws123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        "DASHSCOPE_EMBED_MODEL": "qwen3.7-text-embedding",
        "DASHSCOPE_RERANK_MODEL": "qwen3.7-text-rerank",
        "DASHSCOPE_VISION_MODEL": "qwen3.8-flash",
    }
    out = mod.build_native_overrides(env)
    assert set(out) == {"postgres", "redis", "s3", "es", "user_default_llm"}
    assert "minio" not in out
    assert out["s3"]["endpoint_url"] == "http://127.0.0.1:9000"
    assert out["s3"]["addressing_style"] == "path"
    assert out["es"]["hosts"] == "http://127.0.0.1:9200"
    assert out["es"]["password"] == ""
    models = out["user_default_llm"]["default_models"]
    assert models["chat_model"]["factory"] == "OpenRouter"
    assert models["chat_model"]["name"] == "anthropic/claude-sonnet-4.5"
    assert models["embedding_model"]["factory"] == "Tongyi-Qianwen"
    assert models["embedding_model"]["name"] == "qwen3.7-text-embedding"
    assert models["rerank_model"]["name"] == "qwen3.7-text-rerank"
    assert models["vision_model"]["name"] == "qwen3.8-flash"
    assert models["embedding_model"]["api_key"] == "ds-secret"
    assert (
        models["embedding_model"]["base_url"]
        == "https://ws123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    )
    assert "or-secret" in models["chat_model"]["api_key"]


def test_native_overrides_stay_empty_until_the_switch_is_on():
    mod = _renderer()
    assert mod.build_native_overrides({"RAGFLOW_PG_PASSWORD": "pg-secret"}) == {}


def test_placeholder_provider_keys_are_left_out():
    mod = _renderer()
    out = mod.build_native_overrides(
        {
            "RAGFLOW_NATIVE": "1",
            "RAGFLOW_PG_PASSWORD": "CHANGEME-ragflow-pg-password",
            "DASHSCOPE_API_KEY": "your-dashscope-api-key-here",
            "OPENROUTER_CHAT_MODEL": "your-openrouter-chat-model-here",
            "RAGFLOW_LLM_API_KEY": "your-openrouter-api-key-here",
        }
    )
    assert "postgres" not in out
    assert "user_default_llm" not in out
    assert out["es"]["hosts"] == "http://127.0.0.1:9200"


def test_embedding_provider_selector_defaults_to_dashscope_and_can_pick_openrouter():
    base = {
        "RAGFLOW_NATIVE": "1",
        "DASHSCOPE_API_KEY": "sk-real-looking-0123456789",
        "DASHSCOPE_BASE_URL": "https://example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        "DASHSCOPE_EMBED_MODEL": "qwen3.7-text-embedding",
        "RAGFLOW_LLM_API_KEY": "sk-or-real-looking-0123456789",
        "OPENROUTER_EMBED_MODEL": "google/gemini-embedding-2",
    }
    default = _renderer().build_native_overrides(dict(base))["user_default_llm"]["default_models"][
        "embedding_model"
    ]
    assert default["factory"] == "Tongyi-Qianwen" and default["name"] == "qwen3.7-text-embedding"

    picked = _renderer().build_native_overrides({**base, "RAGFLOW_EMBED_PROVIDER": "openrouter"})[
        "user_default_llm"
    ]["default_models"]["embedding_model"]
    assert picked["factory"] == "OpenRouter" and picked["name"] == "google/gemini-embedding-2"
    assert picked["base_url"].startswith("https://openrouter.ai")

    # Rerank has no OpenRouter client in this RAGFlow tree, so it stays on DashScope.
    rerank = _renderer().build_native_overrides(
        {
            **base,
            "RAGFLOW_EMBED_PROVIDER": "openrouter",
            "DASHSCOPE_RERANK_MODEL": "qwen3.7-text-rerank",
        }
    )["user_default_llm"]["default_models"]["rerank_model"]
    assert rerank["factory"] == "Tongyi-Qianwen"
