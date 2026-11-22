"""Per-tenant model profile (P10-4): env -> profile, key-free sha, the REST recipe and its errors.

RAGFlow is the recording ``FakeHttpClient`` standing in for the tenant's own token client.
"""

from __future__ import annotations

import pytest
from _ragflow_test_fake import FakeHttpClient, FakeResponse

from agents_memory.memory.error_catalog import CATALOG
from agents_memory.memory.errors import MemoryError
from agents_memory.memory.ragflow_models import (
    ModelProfile,
    apply_model_profile,
    model_profile_from_env,
    profile_sha,
)

CHAT_PROVIDER = "OpenRouter"
EMBED = {
    "provider": "Tongyi-Qianwen",
    "instance": "dashscope",
    "base_url": "https://dash.example/v1",
    "api_key": "sk-embed",
    "model": "qwen3.7-text-embedding",
}
CHAT = {
    "provider": CHAT_PROVIDER,
    "instance": "openrouter",
    "base_url": "https://or.example/v1",
    "api_key": "sk-chat",
    "model": "vendor/chat-model",
}
PROFILE = ModelProfile(embedding=EMBED, chat=CHAT)
OK = {"code": 0, "data": True}
ENV_NAMES = (
    "RAGFLOW_EMBED_PROVIDER",
    "DASHSCOPE_API_KEY",
    "DASHSCOPE_BASE_URL",
    "DASHSCOPE_EMBED_MODEL",
    "OPENROUTER_EMBED_MODEL",
    "RAGFLOW_LLM_FACTORY",
    "RAGFLOW_LLM_API_KEY",
    "RAGFLOW_LLM_BASE_URL",
    "OPENROUTER_CHAT_MODEL",
)


def _env(monkeypatch, **values):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    base = {
        "DASHSCOPE_BASE_URL": "https://dash.example/v1",
        "DASHSCOPE_EMBED_MODEL": "qwen3.7-text-embedding",
    }
    for name, value in {**base, **values}.items():
        monkeypatch.setenv(name, value)


def _ok_fake() -> FakeHttpClient:
    return (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK), FakeResponse(OK)])
        .script("POST", "/providers/Tongyi-Qianwen/instances", [FakeResponse(OK)])
        .script("POST", f"/providers/{CHAT_PROVIDER}/instances", [FakeResponse(OK)])
        .script("PATCH", "/models/default", [FakeResponse(OK), FakeResponse(OK)])
    )


def test_profile_from_env_and_sha_hides_keys(monkeypatch):
    _env(monkeypatch, DASHSCOPE_API_KEY="sk-1")
    p = model_profile_from_env()
    assert p.embedding["model"] == "qwen3.7-text-embedding" and "sk-1" not in profile_sha(p)
    assert p.chat is None
    _env(monkeypatch, DASHSCOPE_API_KEY="sk-2")
    assert profile_sha(model_profile_from_env()) != profile_sha(p)


def test_profile_from_env_openrouter_and_chat(monkeypatch):
    _env(
        monkeypatch,
        RAGFLOW_EMBED_PROVIDER="openrouter",
        OPENROUTER_EMBED_MODEL="vendor/embed",
        RAGFLOW_LLM_API_KEY="sk-or",
        OPENROUTER_CHAT_MODEL="vendor/chat",
    )
    p = model_profile_from_env()
    assert (p.embedding["provider"], p.embedding["model"], p.embedding["api_key"]) == (
        "OpenRouter",
        "vendor/embed",
        "sk-or",
    )
    assert p.chat["model"] == "vendor/chat" and p.chat["base_url"] == "https://openrouter.ai/api/v1"
    assert p.embedding["instance"] != p.chat["instance"]


def test_profile_from_env_none_without_embedding(monkeypatch):
    _env(monkeypatch)
    assert model_profile_from_env() is None
    assert model_profile_from_env({}) is None


def test_apply_sends_recipe_in_order():
    fake = _ok_fake()
    sha = apply_model_profile(fake, PROFILE)
    assert [(m, p) for m, p, _ in fake.calls] == [
        ("PUT", "/providers"),
        ("POST", "/providers/Tongyi-Qianwen/instances"),
        ("PATCH", "/models/default"),
        ("PUT", "/providers"),
        ("POST", f"/providers/{CHAT_PROVIDER}/instances"),
        ("PATCH", "/models/default"),
    ]
    assert sha == profile_sha(PROFILE)
    body = fake.calls[1][2]["json"]
    assert body["model_info"] == [
        {"model_name": "qwen3.7-text-embedding", "model_type": ["embedding"]}
    ]
    assert fake.calls[2][2]["json"] == {
        "model_provider": "Tongyi-Qianwen",
        "model_instance": "dashscope",
        "model_name": "qwen3.7-text-embedding",
        "model_type": "embedding",
    }
    assert fake.calls[5][2]["json"]["model_type"] == "chat"


def test_reapply_updates_existing_instance():
    exists = FakeResponse({"code": 102, "message": "Provider Tongyi-Qianwen already exists"})
    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [exists])
        .script(
            "GET",
            "/providers/Tongyi-Qianwen/instances",
            [FakeResponse({"code": 0, "data": [{"instance_name": "dashscope"}]})],
        )
        .script("PUT", "/providers/Tongyi-Qianwen/instances/dashscope", [FakeResponse(OK)])
        .script("PATCH", "/models/default", [FakeResponse(OK)])
    )
    apply_model_profile(fake, ModelProfile(embedding=EMBED, chat=None))
    assert [(m, p) for m, p, _ in fake.calls][2] == (
        "PUT",
        "/providers/Tongyi-Qianwen/instances/dashscope",
    )
    assert fake.calls[2][2]["json"]["instance_name"] == "dashscope"


def test_not_configured():
    with pytest.raises(MemoryError) as e:
        apply_model_profile(FakeHttpClient(), None)
    assert (
        e.value.code == "MODEL_UNAVAILABLE" and e.value.detail.details["reason"] == "not_configured"
    )


TIMEOUT = FakeResponse(
    {"code": 101, "message": "\nTimeout accessing embedding model(qwen3.7-text-embedding)."}
)
EXISTS = FakeResponse({"code": 102, "message": "Provider Tongyi-Qianwen already exists"})


@pytest.mark.parametrize(
    ("response", "reason", "posts"),
    [
        (
            FakeResponse({"code": 101, "message": "Fail to access embedding model.InvalidApiKey"}),
            "provider_rejected",
            1,
        ),
        (FakeResponse({}, 502), "ragflow_unavailable", 2),
        (TIMEOUT, "provider_unavailable", 2),
    ],
)
def test_provider_failure_retries_only_transient(response, reason, posts, caplog):
    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK), EXISTS])
        .script(
            "GET", "/providers/Tongyi-Qianwen/instances", [FakeResponse({"code": 0, "data": []})]
        )
        .script("POST", "/providers/Tongyi-Qianwen/instances", [response, response])
    )
    with pytest.raises(MemoryError) as e:
        apply_model_profile(fake, PROFILE)
    assert e.value.code == "MODEL_UNAVAILABLE" and e.value.detail.details == {"reason": reason}
    assert "sk-embed" not in str(e.value)
    assert sum(m == "POST" for m, _, _ in fake.calls) == posts  # a key rejection is never retried
    assert ("model profile failed after retry" in caplog.text) == (posts == 2)


def test_a_fault_the_retry_absorbs_is_not_logged_as_final(caplog):
    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK), EXISTS])
        .script(
            "GET", "/providers/Tongyi-Qianwen/instances", [FakeResponse({"code": 0, "data": []})]
        )
        .script("POST", "/providers/Tongyi-Qianwen/instances", [TIMEOUT, FakeResponse(OK)])
        .script("PATCH", "/models/default", [FakeResponse(OK)])
    )
    apply_model_profile(fake, ModelProfile(embedding=EMBED, chat=None))
    assert "model profile not applied" in caplog.text and "failed after retry" not in caplog.text


def test_provider_timeout_once_then_applied():
    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK), EXISTS])
        .script(
            "GET", "/providers/Tongyi-Qianwen/instances", [FakeResponse({"code": 0, "data": []})]
        )
        .script("POST", "/providers/Tongyi-Qianwen/instances", [TIMEOUT, FakeResponse(OK)])
        .script("PATCH", "/models/default", [FakeResponse(OK)])
    )
    assert apply_model_profile(fake, ModelProfile(embedding=EMBED, chat=None)) == profile_sha(
        ModelProfile(embedding=EMBED, chat=None)
    )
    assert [(m, p) for m, p, _ in fake.calls][-2:] == [
        ("POST", "/providers/Tongyi-Qianwen/instances"),
        ("PATCH", "/models/default"),
    ]


def test_default_rejected():
    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK)])
        .script("POST", "/providers/Tongyi-Qianwen/instances", [FakeResponse(OK)])
        .script(
            "PATCH", "/models/default", [FakeResponse({"code": 102, "message": "no such model"})]
        )
    )
    with pytest.raises(MemoryError) as e:
        apply_model_profile(fake, ModelProfile(embedding=EMBED, chat=None))
    assert e.value.detail.details == {"reason": "provider_rejected"}


def test_catalog_row():
    row = CATALOG["MODEL_UNAVAILABLE"]
    assert row["http"] == 503 and row["exit"] == 4 and row["zh"]


def test_the_final_fault_line_names_its_scope_and_request(caplog):
    from agents_memory.memory.errors import REQUEST_ID

    fake = (
        FakeHttpClient()
        .script("PUT", "/providers", [FakeResponse(OK), EXISTS])
        .script(
            "GET", "/providers/Tongyi-Qianwen/instances", [FakeResponse({"code": 0, "data": []})]
        )
        .script("POST", "/providers/Tongyi-Qianwen/instances", [TIMEOUT, TIMEOUT])
    )
    token = REQUEST_ID.set("rid-1")
    try:
        with pytest.raises(MemoryError):
            apply_model_profile(fake, PROFILE, "team_x")
    finally:
        REQUEST_ID.reset(token)
    # scripts/acceptance/release.py attributes the fault to a scenario by these two fields.
    assert "failed after retry: provider_unavailable scope=team_x request_id=rid-1" in caplog.text
