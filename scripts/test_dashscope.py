#!/usr/bin/env python3
"""Call the DashScope models named in secrets.env. Prints status, never values.

Run with the ragflow conda interpreter, from anywhere:

    /path/to/envs/ragflow/bin/python scripts/test_dashscope.py
"""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

_MARKERS = ("changeme", "your-", "<", "placeholder", "example")


def _load_secrets(path: Path) -> None:
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ[key] = value.strip().strip("'\"")  # secrets.env quotes shell-unsafe values


def _filled(name: str) -> bool:
    value = os.environ.get(name, "")
    lowered = value.lower()
    return bool(value) and not any(marker in lowered for marker in _MARKERS)


def _redact(text: str) -> str:
    text = re.sub(r"sk-[A-Za-z0-9]+", "<key>", text)
    text = re.sub(r"https?://\S+", "<url>", text)
    return text[:400]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    ragflow = root / "ragflow"
    secrets = root / "secrets.env"
    if not secrets.is_file():
        print(
            "MISSING secrets.env. Run ./scripts/gen_secrets.sh (it copies "
            "config/secrets.env.example) and fill the DashScope lines."
        )
        return 1
    _load_secrets(secrets)
    sys.path.insert(0, str(ragflow))

    required = (
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_BASE_URL",
        "DASHSCOPE_EMBED_MODEL",
        "DASHSCOPE_RERANK_MODEL",
        "DASHSCOPE_VISION_MODEL",
    )
    missing = [name for name in required if not _filled(name)]
    if missing:
        print("PLACEHOLDER " + " ".join(missing))
        return 1

    base = os.environ["DASHSCOPE_BASE_URL"]
    key = os.environ["DASHSCOPE_API_KEY"]
    host = urlparse(base).hostname or ""
    suffix = host.split(".", 1)[1] if "." in host else "unknown-host"
    print(f"host_suffix={suffix}")

    failed = False

    from rag.llm.embedding_model import QWenEmbed

    embed_model = os.environ["DASHSCOPE_EMBED_MODEL"]
    try:
        vector, tokens = QWenEmbed(key, embed_model, base_url=base).encode_queries(
            "clothes quality is excellent"
        )
        print(f"EMBED_OK model={embed_model} dim={len(vector)} tokens={tokens}")
    except Exception as exc:
        failed = True
        print(f"EMBED_FAIL model={embed_model}")
        print(_redact(str(exc)))

    from rag.llm.rerank_model import QWenRerank

    rerank_model = os.environ["DASHSCOPE_RERANK_MODEL"]
    try:
        scores, tokens = QWenRerank(key, rerank_model, base_url=base).similarity(
            "wool sweater",
            ["a red wool sweater", "the weather forecast for tuesday"],
        )
        print(
            f"RERANK_OK model={rerank_model} scores={[round(float(score), 3) for score in scores]} tokens={tokens}"
        )
    except Exception as exc:
        failed = True
        print(f"RERANK_FAIL model={rerank_model}")
        print(_redact(str(exc)))

    from PIL import Image
    from rag.llm.cv_model import QWenCV

    vision_model = os.environ["DASHSCOPE_VISION_MODEL"]
    image = io.BytesIO()
    Image.new("RGB", (32, 32), (220, 20, 20)).save(image, format="PNG")
    image.seek(0)
    try:
        text, tokens = QWenCV(
            key, vision_model, lang="English", base_url=base
        ).describe_with_prompt(
            image,
            "What is the dominant color? Answer with one word.",
        )
        answer = text.strip().splitlines()[0][:40]
        print(f"VISION_OK model={vision_model} tokens={tokens} answer={answer}")
    except Exception as exc:
        failed = True
        print(f"VISION_FAIL model={vision_model}")
        print(_redact(str(exc)))

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
