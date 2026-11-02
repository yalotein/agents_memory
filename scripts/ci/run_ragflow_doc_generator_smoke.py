"""Exercise real deterministic DocGenerator Canvas paths without remote storage."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ragflow"))

from agent.canvas import Canvas
from agent.component.docs_generator import DocGenerator
from common import settings


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put(self, tenant_id: str, doc_id: str, data: bytes) -> None:
        key = (tenant_id, doc_id)
        if key in self.objects:
            raise AssertionError(f"duplicate generated doc id: {doc_id}")
        self.objects[key] = data


def _node(params: dict[str, Any]) -> dict[str, Any]:
    return {
        "obj": {
            "component_name": "DocGenerator",
            "params": {
                **params,
                "outputs": {
                    "doc_id": {"value": "", "type": "string"},
                    "filename": {"value": "", "type": "string"},
                    "mime_type": {"value": "", "type": "string"},
                    "size": {"value": 0, "type": "number"},
                    "download": {"value": "", "type": "string"},
                },
            },
        },
        "downstream": [],
        "upstream": ["begin"],
    }


async def _run_format(
    output_format: str, storage: MemoryStorage, output_dir: Path
) -> dict[str, Any]:
    tenant = "qa-doc-generator-smoke"
    content = "# QA document\n\nGenerated **locally**."
    dsl = {
        "components": {
            "begin": {
                "obj": {"component_name": "Begin", "params": {}},
                "downstream": ["document"],
                "upstream": [],
            },
            "document": _node(
                {
                    "output_format": output_format,
                    "content": content,
                    "filename": "QA / unsafe:name",
                    "add_timestamp": False,
                    "add_page_numbers": True,
                    "header_text": "QA HEADER" if output_format == "pdf" else "",
                    "footer_text": "QA FOOTER" if output_format == "pdf" else "",
                    "watermark_text": "QA WATERMARK" if output_format == "pdf" else "",
                    "include_download_info_in_content": False,
                    "font_size": 12,
                }
            ),
        },
        "history": [],
        "retrieval": [],
        "memory": [],
        "path": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": tenant,
            "sys.conversation_turns": 0,
            "sys.files": [],
            "sys.history": [],
        },
    }
    canvas = Canvas(json.dumps(dsl), tenant_id=tenant, task_id=f"qa-doc-{output_format}")
    events = [event async for event in canvas.run()]
    component = canvas.get_component_obj("document")
    metadata = json.loads(component.output("download"))
    doc_id = component.output("doc_id")
    key = (tenant, doc_id)
    if key not in storage.objects:
        raise AssertionError(f"{output_format}: generated file was not written to storage")
    stored = storage.objects[key]
    if output_format == "docx":
        from docx import Document

        document_text = "\n".join(
            paragraph.text for paragraph in Document(BytesIO(stored)).paragraphs
        )
        if "QA document" not in document_text or "Generated" not in document_text:
            raise AssertionError(f"{output_format}: converted output omitted fixture content")
    elif output_format == "pdf":
        from pypdf import PdfReader

        pages = PdfReader(BytesIO(stored)).pages
        document_text = "\n".join(page.extract_text() or "" for page in pages)
        if (
            len(pages) != 1
            or "QA document" not in document_text
            or "Generated" not in document_text
        ):
            raise AssertionError(f"{output_format}: converted document content/page count mismatch")
        if not all(marker in document_text for marker in ("QA HEADER", "QA FOOTER", "Page 1")):
            raise AssertionError(f"{output_format}: expected header/footer/page overlay missing")
    elif b"QA document" not in stored or b"Generated" not in stored:
        raise AssertionError(f"{output_format}: converted output omitted fixture content")
    encoded = base64.b64decode(metadata["base64"], validate=True)
    if encoded != stored or metadata["size"] != len(stored):
        raise AssertionError(f"{output_format}: download metadata does not match stored bytes")
    if component.output("filename") != metadata["filename"] or "/" in metadata["filename"]:
        raise AssertionError(
            f"{output_format}: filename was not sanitized: {metadata['filename']!r}"
        )
    if component.output("mime_type") != metadata["mime_type"]:
        raise AssertionError(f"{output_format}: MIME output mismatch")
    if list(output_dir.iterdir()):
        raise AssertionError(f"{output_format}: temporary generated file was not cleaned")
    if any(event.get("event") == "workflow_failed" for event in events):
        raise AssertionError(f"{output_format}: Canvas workflow failed")
    if not any(event.get("event") == "workflow_finished" for event in events):
        raise AssertionError(f"{output_format}: Canvas workflow did not finish")
    return {
        "format": output_format,
        "mime_type": metadata["mime_type"],
        "filename": metadata["filename"],
        "size": len(stored),
        "stored_once": True,
        "download_bytes_match_storage": True,
        "temporary_file_cleaned": True,
    }


async def _run() -> dict[str, Any]:
    Canvas.is_canceled = lambda _self: False
    storage = MemoryStorage()
    original_storage = settings.STORAGE_IMPL
    original_output_dir = DocGenerator._default_output_directory
    with tempfile.TemporaryDirectory(prefix="am-doc-generator-") as temp:
        output_dir = Path(temp)
        DocGenerator._default_output_directory = str(output_dir)
        settings.STORAGE_IMPL = storage
        try:
            outputs = [
                await _run_format(fmt, storage, output_dir)
                for fmt in ("txt", "markdown", "html", "docx", "pdf")
            ]
        finally:
            settings.STORAGE_IMPL = original_storage
            DocGenerator._default_output_directory = original_output_dir
    return {
        "status": "PASS",
        "formats": outputs,
        "storage": "ephemeral in-memory test double",
        "provider_calls": 0,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, sort_keys=True))
