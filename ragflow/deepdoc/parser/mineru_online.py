#
#  Official mineru.net client. RAGFlow's other MinerU path posts to a
#  self-hosted /file_parse server and sends no token. This module speaks
#  the Precision Extract batch API: request an upload URL, PUT the file,
#  poll, then download the result zip.
#
import logging
import os
import shutil
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Optional

import requests

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "https://mineru.net"
POLL_INTERVAL_SECONDS = 3
DEFAULT_TIMEOUT_SECONDS = 1800


def model_version_for_backend(backend: str, explicit: str = "") -> str:
    chosen = (explicit or "").strip()
    if chosen:
        return chosen
    name = (backend or "").strip().lower()
    if name.startswith("vlm") or name.startswith("hybrid"):
        return "vlm"
    return "pipeline"


def _headers(token: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }


def _safe_extract_zip(zip_path: str, extract_to: str) -> None:
    base_dir = Path(extract_to).resolve()
    with zipfile.ZipFile(zip_path, "r") as zip_ref:
        for member in zip_ref.infolist():
            if member.flag_bits & 0x1:
                raise RuntimeError(f"[MinerU] Encrypted zip entry not supported: {member.filename}")
            name = member.filename.replace("\\", "/")
            parts = [part for part in name.split("/") if part not in ("", ".")]
            if any(part == ".." for part in parts):
                raise RuntimeError(f"[MinerU] Unsafe zip path: {member.filename}")
            if not parts:
                continue
            dest = (base_dir / os.path.join(*parts)).resolve(strict=False)
            if dest != base_dir and base_dir not in dest.parents:
                raise RuntimeError(f"[MinerU] Unsafe zip path: {member.filename}")
            if member.is_dir() or name.endswith("/"):
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zip_ref.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)


def parse_local_file(
    pdf_path: Path,
    output_dir: Path,
    *,
    token: str,
    api_base: str = DEFAULT_API_BASE,
    model_version: str = "vlm",
    language: str = "ch",
    formula_enable: bool = True,
    table_enable: bool = True,
    page_ranges: str = "",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    callback: Optional[Callable] = None,
) -> Path:
    """Upload one local file to mineru.net and return the extracted result directory."""
    if not token:
        raise RuntimeError("[MinerU] MINERU_API_TOKEN is empty.")
    if not pdf_path.is_file():
        raise RuntimeError(f"[MinerU] PDF file not exists: {pdf_path}")

    base = api_base.rstrip("/")
    file_name = pdf_path.name
    data_id = uuid.uuid4().hex
    body = {
        "files": [{"name": file_name, "data_id": data_id}],
        "model_version": model_version or "vlm",
        "enable_formula": bool(formula_enable),
        "enable_table": bool(table_enable),
        "language": language or "ch",
    }
    if page_ranges:
        body["page_ranges"] = page_ranges

    if callback:
        callback(0.20, "[MinerU] Requesting an upload URL from mineru.net")
    created = requests.post(f"{base}/api/v4/file-urls/batch", headers=_headers(token), json=body, timeout=60)
    created.raise_for_status()
    payload = created.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"[MinerU] mineru.net rejected the upload request: {payload.get('msg')}")
    batch_id = payload["data"]["batch_id"]
    upload_urls = payload["data"]["file_urls"]
    if len(upload_urls) != 1:
        raise RuntimeError("[MinerU] mineru.net returned an unexpected number of upload URLs.")

    # The signed upload URL must not be logged. It can carry credentials.
    with open(pdf_path, "rb") as handle:
        uploaded = requests.put(upload_urls[0], data=handle, timeout=timeout_seconds)
    if uploaded.status_code != 200:
        raise RuntimeError(f"[MinerU] mineru.net upload failed with status {uploaded.status_code}.")

    deadline = time.monotonic() + timeout_seconds
    zip_url = ""
    while time.monotonic() < deadline:
        polled = requests.get(
            f"{base}/api/v4/extract-results/batch/{batch_id}",
            headers=_headers(token),
            timeout=60,
        )
        polled.raise_for_status()
        result = polled.json()
        if result.get("code") != 0:
            raise RuntimeError(f"[MinerU] mineru.net result query failed: {result.get('msg')}")
        items = result.get("data", {}).get("extract_result") or []
        item = next((entry for entry in items if entry.get("file_name") == file_name), items[0] if items else None)
        state = (item or {}).get("state", "")
        logger.info("[MinerU] mineru.net batch %s state=%s", batch_id, state)
        if callback:
            callback(0.40, f"[MinerU] mineru.net state={state}")
        if state == "done":
            zip_url = item.get("full_zip_url") or ""
            break
        if state == "failed":
            raise RuntimeError(f"[MinerU] mineru.net parse failed: {item.get('err_msg') or 'unknown error'}")
        time.sleep(POLL_INTERVAL_SECONDS)
    else:
        raise RuntimeError("[MinerU] mineru.net parse timed out.")

    if not zip_url:
        raise RuntimeError("[MinerU] mineru.net finished without a result zip.")

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = Path(tempfile.mkdtemp(prefix=f"{pdf_path.stem}_mineru_", dir=str(output_dir)))
    zip_path = output_dir / f"{output_path.name}.zip"
    downloaded = requests.get(zip_url, timeout=timeout_seconds, stream=True)
    downloaded.raise_for_status()
    with open(zip_path, "wb") as handle:
        for chunk in downloaded.iter_content(chunk_size=1024 * 256):
            if chunk:
                handle.write(chunk)
    _safe_extract_zip(str(zip_path), str(output_path))
    if callback:
        callback(0.55, "[MinerU] mineru.net result downloaded")
    return output_path
