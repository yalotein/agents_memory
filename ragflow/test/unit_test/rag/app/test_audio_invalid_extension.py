#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

from __future__ import annotations

from pathlib import Path

import pytest

from rag.app import audio


@pytest.mark.p2
def test_missing_extension_reports_error():
    """A file without an extension is reported via the failure callback."""
    messages: list[tuple] = []

    def callback(prog=None, msg=""):
        messages.append((prog, msg))

    res = audio.chunk("no_extension_file", b"data", tenant_id="t", lang="english", callback=callback)

    assert res == []
    assert messages and messages[-1][0] == -1
    assert "No extension detected" in messages[-1][1]


@pytest.mark.p2
def test_unsupported_extension_reports_error():
    messages: list[tuple] = []

    def callback(prog=None, msg=""):
        messages.append((prog, msg))

    res = audio.chunk("song.xyz", b"data", tenant_id="t", lang="english", callback=callback)

    assert res == []
    assert messages and messages[-1][0] == -1
    assert "not supported yet" in messages[-1][1]


def test_supported_audio_is_transcribed_and_temporary_file_is_removed(monkeypatch):
    """A supported audio file reaches ASR and is cleaned up after success."""
    audio_bytes = b"isolated audio fixture"
    seen: dict[str, object] = {}

    class FakeBundle:
        def __init__(self, tenant_id, model_config, lang):
            seen["bundle"] = (tenant_id, model_config, lang)

        def transcription(self, path):
            audio_path = Path(path)
            seen["path"] = audio_path
            assert audio_path.read_bytes() == audio_bytes
            return "The test recording says hello."

    monkeypatch.setattr(audio, "get_tenant_default_model_by_type", lambda *_: "fake-asr")
    monkeypatch.setattr(audio, "LLMBundle", FakeBundle)
    tokenized: list[tuple[dict, str, bool, str]] = []
    monkeypatch.setattr(
        audio,
        "tokenize",
        lambda doc, text, english, language: tokenized.append((doc, text, english, language)),
    )
    callbacks = []

    chunks = audio.chunk(
        "fixture.wav",
        audio_bytes,
        tenant_id="tenant-test",
        lang="english",
        callback=lambda *args, **kwargs: callbacks.append((args, kwargs)),
    )

    assert len(chunks) == 1
    assert chunks[0]["docnm_kwd"] == "fixture.wav"
    assert seen["bundle"] == ("tenant-test", "fake-asr", "english")
    assert tokenized == [(chunks[0], "The test recording says hello.", True, "english")]
    assert not Path(seen["path"]).exists()
    assert not any(kwargs.get("prog") == -1 for _, kwargs in callbacks)


def test_audio_parser_indexes_provider_segment_timestamps(monkeypatch):
    class FakeBundle:
        def __init__(self, tenant_id, model_config, lang):
            pass

        def transcription_with_timestamps(self, path):
            assert Path(path).read_bytes() == b"timestamped audio fixture"
            return "hello world", [{"start": 0.25, "end": 1.75, "text": " Hello world."}]

    monkeypatch.setattr(audio, "get_tenant_default_model_by_type", lambda *_: "fake-asr")
    monkeypatch.setattr(audio, "LLMBundle", FakeBundle)
    tokenized: list[str] = []
    monkeypatch.setattr(audio, "tokenize", lambda doc, text, *_args, **_kwargs: tokenized.append(text))

    chunks = audio.chunk(
        "fixture.wav",
        b"timestamped audio fixture",
        tenant_id="tenant-test",
        lang="english",
        callback=lambda *_args, **_kwargs: None,
    )

    assert len(chunks) == 1
    assert tokenized == ["[0.25s–1.75s] Hello world."]
