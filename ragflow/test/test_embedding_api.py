#!/usr/bin/env python
"""Test if OpenRouter embedding API is working"""

import requests
import time

API_KEY = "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"
BASE_URL = "https://openrouter.ai/api/v1"
MODEL = "openai/text-embedding-3-small"

headers = {
    "Authorization": f"Bearer {API_KEY}",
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
    print(f"Sending request... (timeout=30s)")
    
    response = requests.post(
        f"{BASE_URL}/embeddings",
        headers=headers,
        json=payload,
        timeout=30,
    )
    
    elapsed = time.time() - start
    
    print(f"✓ Response received in {elapsed:.2f}s")
    print(f"Status code: {response.status_code}")
    print(f"Response: {response.text[:500]}")
    
    if response.status_code == 200:
        data = response.json()
        if "data" in data and len(data["data"]) > 0:
            embedding_dim = len(data["data"][0].get("embedding", []))
            print(f"\n✓ Embedding successful! Dimension: {embedding_dim}")
        else:
            print(f"\n✗ Unexpected response format")
    else:
        print(f"\n✗ Request failed with status {response.status_code}")
        
except requests.exceptions.Timeout:
    print(f"\n✗ Request TIMED OUT after 30s")
    print("This is likely the cause of document processing failures!")
    
except Exception as e:
    print(f"\n✗ Error: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)






