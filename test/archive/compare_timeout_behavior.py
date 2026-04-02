#!/usr/bin/env python
import os
import time
import importlib

BASE_URL = "https://openrouter.ai/api/v1"
MODEL = "openai/text-embedding-3-small"


def require_api_key() -> str:
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is required")
    return api_key


def run_requests_case(api_key: str) -> None:
    requests = importlib.import_module("requests")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": MODEL,
        "input": "Test embedding with requests",
    }
    start = time.time()
    response = requests.post(f"{BASE_URL}/embeddings", headers=headers, json=payload)
    elapsed = time.time() - start
    print(f"requests: status={response.status_code}, elapsed={elapsed:.2f}s")


def run_openai_case(api_key: str, timeout_seconds: int | None, label: str) -> None:
    OpenAI = importlib.import_module("openai").OpenAI

    start = time.time()
    client = OpenAI(api_key=api_key, base_url=BASE_URL, timeout=timeout_seconds)
    response = client.embeddings.create(model=MODEL, input=f"Test embedding: {label}")
    elapsed = time.time() - start
    print(f"{label}: dim={len(response.data[0].embedding)}, elapsed={elapsed:.2f}s")


def main() -> int:
    api_key = require_api_key()
    print("=" * 80)
    print("Embedding timeout behavior comparison")
    print("=" * 80)

    try:
        run_requests_case(api_key)
        run_openai_case(api_key, None, "openai-default-timeout")
        run_openai_case(api_key, int(os.environ.get("LM_TIMEOUT_SECONDS", "600")), "openai-ragflow-timeout")
        run_openai_case(api_key, 10, "openai-short-timeout")
    except Exception as e:
        print(f"comparison failed: {e}")
        return 1

    print("=" * 80)
    print("Comparison completed")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
