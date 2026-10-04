#!/usr/bin/env python3
"""Parse MinerU's public demo PDF with the token in secrets.env.

Prints status only. Never prints the token or the signed upload URL.

    /path/to/envs/ragflow/bin/python scripts/test_mineru.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

_MARKERS = ("changeme", "your-", "<", "placeholder", "example")
_DEMO_PDF = "https://cdn-mineru.openxlab.org.cn/demo/example.pdf"


def _load_secrets(path: Path) -> None:
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ[key] = value


def _filled(name: str) -> bool:
    value = os.environ.get(name, "")
    lowered = value.lower()
    return bool(value) and not any(marker in lowered for marker in _MARKERS)


def _redact(text: str) -> str:
    text = re.sub(r"Bearer\s+\S+", "Bearer <token>", text)
    text = re.sub(r"sk-[A-Za-z0-9]+", "<key>", text)
    text = re.sub(r"https?://\S+", "<url>", text)
    return text[:400]


def classify(exc: Exception) -> tuple[str, int, str]:
    """Map a failure to (tag, exit code, message); the message never carries a URL or token."""
    text = str(exc)
    if "timed out" in text:
        return ("MINERU_PENDING", 2, "mineru.net accepted the upload but the task stayed pending. Check the account's task quota at mineru.net, then retry; this is the hosted queue, not the token.")
    if "CERTIFICATE_VERIFY_FAILED" in text or "SSLCertVerificationError" in text:
        return ("MINERU_CDN_CERT", 3, "a mineru.net CDN fails TLS verification (provider-side certificate). Do not disable verification; retry later.")
    return ("MINERU_FAIL", 1, _redact(text))


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    secrets = root / "secrets.env"
    if not secrets.is_file():
        print("MISSING secrets.env. Copy secrets.env.example and set MINERU_API_TOKEN.")
        return 1
    _load_secrets(secrets)
    if not _filled("MINERU_API_TOKEN"):
        print("PLACEHOLDER MINERU_API_TOKEN")
        return 1

    demo = Path("/tmp/mineru-example.pdf")
    if not demo.is_file() or demo.stat().st_size < 1000:
        try:
            urllib.request.urlretrieve(_DEMO_PDF, demo)
        except Exception as exc:  # the demo PDF is served from the same CDN family
            tag, code, message = classify(exc)
            print(f"{tag}\n{message}")
            return code

    online_path = root / "ragflow" / "deepdoc" / "parser" / "mineru_online.py"
    spec = importlib.util.spec_from_file_location("mineru_online", online_path)
    online = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(online)

    version = os.environ.get("MINERU_MODEL_VERSION") or "vlm"
    base = os.environ.get("MINERU_API_BASE") or "https://mineru.net"
    print(f"model_version={version}")
    try:
        result = online.parse_local_file(
            demo,
            Path("/tmp/mineru-out"),
            token=os.environ["MINERU_API_TOKEN"],
            api_base=base,
            model_version=version,
            language="en",
            timeout_seconds=int(os.environ.get("MINERU_TEST_TIMEOUT", "150")),
        )
    except Exception as exc:
        tag, code, message = classify(exc)
        print(f"{tag}\n{message}")
        return code

    files = [path for path in result.rglob("*") if path.is_file()]
    sys.path.insert(0, str(root / "ragflow"))
    from deepdoc.parser.mineru_parser import MinerUParser

    blocks = MinerUParser(mineru_token="present")._read_output(result, demo.stem, method="auto", backend=version)
    kinds = {}
    for block in blocks:
        kind = block.get("type", "?")
        kinds[kind] = kinds.get(kind, 0) + 1
    print(f"MINERU_OK state=done files={len(files)} blocks={len(blocks)} types={json.dumps(kinds, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
