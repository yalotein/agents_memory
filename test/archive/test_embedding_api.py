#!/usr/bin/env python
import os
import time
import importlib

BASE_URL = "https://openrouter.ai/api/v1"
MODEL = "openai/text-embedding-3-small"


def main() -> int:
    requests = importlib.import_module("requests")

    api_key = os.getenv("OPENROUTER_API_KEY", "")
    if not api_key:
        print("OPENROUTER_API_KEY is required")
        return 1

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": MODEL,
        "input": "Test text for embedding",
    }

    print("=" * 60)
    print("Testing OpenRouter Embedding API")
    print("=" * 60)
    print(f"Model: {MODEL}")
    print(f"URL: {BASE_URL}/embeddings")
    print()

    try:
        start = time.time()
        print("Sending request... (timeout=30s)")
        response = requests.post(
            f"{BASE_URL}/embeddings",
            headers=headers,
            json=payload,
            timeout=30,
        )
        elapsed = time.time() - start

        print(f"Response received in {elapsed:.2f}s")
        print(f"Status code: {response.status_code}")
        print(f"Response: {response.text[:500]}")

        if response.status_code == 200:
            data = response.json()
            if "data" in data and len(data["data"]) > 0:
                embedding_dim = len(data["data"][0].get("embedding", []))
                print(f"\nEmbedding successful. Dimension: {embedding_dim}")
            else:
                print("\nUnexpected response format")
                return 1
        else:
            print(f"\nRequest failed with status {response.status_code}")
            return 1
    except requests.exceptions.Timeout:
        print("\nRequest timed out after 30s")
        return 1
    except Exception as e:
        print(f"\nError: {e}")
        return 1

    print("\n" + "=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
