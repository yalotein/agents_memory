#!/usr/bin/env python
"""Quick test to verify document processing and ask functionality"""

import requests
import json
import time

BASE_URL = "http://127.0.0.1:9380/v1"
AUTH = "IjM3YjdhNGY0ZDQxYTExZjA5Y2Y5YWMxZjZiNDg4ZjU3Ig.aTadhw.6gB7oBaa9ZqJSG4S2Axwz4QCyWg"
KB_ID = "37d145e4d41a11f0b4a0ac1f6b488f57"
DOC_ID = "37f03666d41a11f0bdb4ac1f6b488f57"

headers = {
    "Authorization": AUTH,
    "Content-Type": "application/json"
}

print("=" * 60)
print("Step 1: Check document status")
print("=" * 60)

resp = requests.post(
    f"{BASE_URL}/document/infos",
    headers=headers,
    json={"doc_ids": [DOC_ID]},
    timeout=10
)

print(f"Status code: {resp.status_code}")
data = resp.json()
print(f"Response: {json.dumps(data, indent=2, ensure_ascii=False)[:500]}")

if data.get("code") == 0 and data.get("data"):
    doc = data["data"][0]
    print(f"\nDocument info:")
    print(f"  - run: {doc.get('run')}")
    print(f"  - status: {doc.get('status')}")
    print(f"  - progress: {doc.get('progress')}")
    print(f"  - chunk_num: {doc.get('chunk_num')}")
    print(f"  - token_num: {doc.get('token_num')}")

print("\n" + "=" * 60)
print("Step 2: Try conversation ask")
print("=" * 60)

ask_payload = {
    "question": "Summarize this document",
    "kb_ids": [KB_ID]
}

print(f"Request: {json.dumps(ask_payload, indent=2)}")

try:
    resp = requests.post(
        f"{BASE_URL}/conversation/ask",
        headers=headers,
        json=ask_payload,
        timeout=30,
        stream=True
    )
    
    print(f"Status code: {resp.status_code}")
    print("\nResponse (streaming):")
    
    for line in resp.iter_lines():
        if line:
            text = line.decode('utf-8')
            print(f"  {text[:200]}")
            if len(text) > 200:
                print(f"    ... (truncated)")
                
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("Test complete")
print("=" * 60)








