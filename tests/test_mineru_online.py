"""The official mineru.net client uploads, polls, and unpacks a result zip."""

import importlib.util
import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest


def _module():
    path = Path(__file__).resolve().parents[1] / "ragflow" / "deepdoc" / "parser" / "mineru_online.py"
    spec = importlib.util.spec_from_file_location("mineru_online", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_model_version_follows_backend_unless_overridden():
    mod = _module()
    assert mod.model_version_for_backend("pipeline") == "pipeline"
    assert mod.model_version_for_backend("vlm-http-client") == "vlm"
    assert mod.model_version_for_backend("pipeline", "vlm") == "vlm"


def test_parse_local_file_uses_batch_upload_and_poll(tmp_path):
    mod = _module()
    pdf = tmp_path / "note.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    out = tmp_path / "out"
    out.mkdir()

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as archive:
        archive.writestr("note_content_list.json", json.dumps([{"type": "text", "text": "hello"}]))
    zip_bytes = zip_buf.getvalue()

    class Response:
        def __init__(self, payload=None, status=200, content=b""):
            self.status_code = status
            self._payload = payload or {}
            self.content = content

        def raise_for_status(self):
            if self.status_code >= 400:
                raise AssertionError(self.status_code)

        def json(self):
            return self._payload

        def iter_content(self, chunk_size=1024):
            yield self.content

    polls = {"n": 0}

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url == "https://mineru.net/api/v4/file-urls/batch"
        assert headers["Authorization"] == "Bearer test-token"
        assert json["files"][0]["name"] == "note.pdf"
        assert json["model_version"] == "vlm"
        return Response({"code": 0, "msg": "ok", "data": {"batch_id": "batch-1", "file_urls": ["https://upload.example/put"]}})

    def fake_put(url, data=None, timeout=None):
        assert url == "https://upload.example/put"
        assert data.read() == b"%PDF-1.4"
        return Response(status=200)

    def fake_get(url, headers=None, timeout=None, stream=False):
        if "extract-results" in url:
            polls["n"] += 1
            state = "running" if polls["n"] == 1 else "done"
            item = {"file_name": "note.pdf", "state": state, "err_msg": ""}
            if state == "done":
                item["full_zip_url"] = "https://cdn.example/result.zip"
            return Response({"code": 0, "msg": "ok", "data": {"extract_result": [item]}})
        assert url == "https://cdn.example/result.zip"
        return Response(content=zip_bytes)

    with patch.object(mod.requests, "post", fake_post), patch.object(mod.requests, "put", fake_put), patch.object(mod.requests, "get", fake_get), patch.object(mod.time, "sleep"):
        result = mod.parse_local_file(pdf, out, token="test-token", model_version="vlm", language="en")

    assert (result / "note_content_list.json").is_file()
    assert polls["n"] == 2


def test_parse_local_file_refuses_a_failed_task(tmp_path):
    mod = _module()
    pdf = tmp_path / "note.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "code": 0,
                "data": {
                    "batch_id": "batch-1",
                    "file_urls": ["https://upload.example/put"],
                    "extract_result": [{"file_name": "note.pdf", "state": "failed", "err_msg": "bad file"}],
                },
            }

    def fake_post(*_args, **_kwargs):
        return Response()

    def fake_put(*_args, **_kwargs):
        return type("Put", (), {"status_code": 200})()

    def fake_get(*_args, **_kwargs):
        return Response()

    with (
        patch.object(mod.requests, "post", fake_post),
        patch.object(mod.requests, "put", fake_put),
        patch.object(mod.requests, "get", fake_get),
        pytest.raises(RuntimeError, match="bad file"),
    ):
        mod.parse_local_file(pdf, tmp_path, token="test-token")
