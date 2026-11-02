"""OpenRouter model discovery and capability adapters used by R04."""

import pytest

from common.constants import LLMType
from rag.llm.model_meta import OpenRouter
from rag.llm.rerank_model import OpenRouterRerank
from rag.llm.sequence2txt_model import OpenRouterSeq2txt
from rag.llm.tts_model import OpenRouterTTS

pytestmark = pytest.mark.p2


def test_openrouter_discovers_rerank_speech_and_existing_modalities():
    provider = OpenRouter(api_key="test-key", base_url="https://openrouter.ai/api/v1")
    models = provider._format_model_list(
        {
            "data": [
                {
                    "id": "cohere/rerank-v3.5",
                    "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                },
                {
                    "id": "mistralai/voxtral-mini-tts-2603",
                    "architecture": {"input_modalities": ["text"], "output_modalities": ["speech"]},
                },
                {
                    "id": "openai/whisper-1",
                    "architecture": {"input_modalities": ["audio"], "output_modalities": ["transcription"]},
                },
                {
                    "id": "openai/gpt-4o-mini",
                    "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                },
            ]
        }
    )
    by_name = {model["name"]: model["model_types"] for model in models}

    assert by_name["cohere/rerank-v3.5"] == [LLMType.RERANK.value]
    assert by_name["mistralai/voxtral-mini-tts-2603"] == [LLMType.TTS.value]
    assert by_name["openai/whisper-1"] == [LLMType.ASR.value]
    assert by_name["openai/gpt-4o-mini"] == [LLMType.CHAT.value, LLMType.VISION.value]


def test_openrouter_rerank_factory_uses_openrouter_rerank_endpoint():
    assert OpenRouterRerank._FACTORY_NAME == "OpenRouter"
    model = OpenRouterRerank("test-key", "cohere/rerank-v3.5", base_url="https://openrouter.ai/api/v1")
    assert model.base_url == "https://openrouter.ai/api/v1/rerank"


def test_openrouter_asr_factory_uses_openai_compatible_transcription_endpoint():
    assert OpenRouterSeq2txt._FACTORY_NAME == "OpenRouter"
    model = OpenRouterSeq2txt("test-key", "openai/whisper-1", base_url="https://openrouter.ai/api/v1")
    assert model.model_name == "openai/whisper-1"
    assert model.base_url == "https://openrouter.ai/api/v1"


def test_openrouter_tts_factory_uses_supported_voice_and_mp3():
    assert OpenRouterTTS._FACTORY_NAME == "OpenRouter"
    model = OpenRouterTTS("test-key", "mistralai/voxtral-mini-tts-2603", base_url="https://openrouter.ai/api/v1")
    assert model._build_payload("A short test.") == {
        "model": "mistralai/voxtral-mini-tts-2603",
        "voice": "en_paul_neutral",
        "input": "A short test.",
        "response_format": "mp3",
    }


def test_openrouter_tts_rejects_unconfigured_voice_instead_of_sending_bad_request():
    model = OpenRouterTTS("test-key", "unknown/tts-model", base_url="https://openrouter.ai/api/v1")
    with pytest.raises(ValueError, match="No default voice is configured"):
        model._build_payload("A short test.")
