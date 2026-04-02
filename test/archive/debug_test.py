#!/usr/bin/env python
"""Debug script to see where test_interface_endpoints gets stuck"""

import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(__file__))

import requests
import json
import time
from pathlib import Path
from uuid import uuid4

BASE_URL = "http://127.0.0.1:9380/v1"
TEST_FILE = Path("/home/xiaozhou/Projects/test_files/abstract.png")

# Step 1: Register/Login
print("=" * 60)
print("Step 1: Register/Login")
print("=" * 60)

ENCRYPTED_PASSWORD = (
    "ctAseGvejiaSWWZ88T/m4FQVOpQyUvP+x7sXtdv3feqZACiQleuewkUi35E16wSd5C5QcnkkcV9cYc8TKPTRZlxappDuirxghxoOvFcJxFU4ixLsDfN33jCHRoDUW81IH9zjij/vaw8IbVyb6vuwg6MX6inOEBRRzVbRYxXOu1wkWY6SsI8X70oF9aeLFp/PzQpjoe/YbSqpTq8qqrmHzn9vO+yvyYyvmDsphXeX8f7fp9c7vUsfOCkM+gHY3PadG+QHa7KI7mzTKgUTZImK6BZtfRBATDTthEUbbaTewY4H0MnWiCeeDhcbeQao6cFy1To8pE3RpmxnGnS8BsBn8w=="
)

email = f"debug_{uuid4().hex[:8]}@tester.local"
register_payload = {
    "nickname": "Debug Test",
    "email": email,
    "password": ENCRYPTED_PASSWORD,
}

try:
    register_resp = requests.post(f"{BASE_URL}/user/register", json=register_payload, timeout=30)
    print(f"Register status: {register_resp.status_code}")
    auth_header = register_resp.headers.get("Authorization")
    
    if not auth_header:
        print("Registration failed, trying login...")
        login_resp = requests.post(
            f"{BASE_URL}/user/login",
            json={"email": email, "password": ENCRYPTED_PASSWORD},
            timeout=30,
        )
        auth_header = login_resp.headers["Authorization"]
    
    print(f"Auth: {auth_header[:50]}...")
except Exception as e:
    print(f"Auth failed: {e}")
    sys.exit(1)

# Step 2: Create KB
print("\n" + "=" * 60)
print("Step 2: Create KB")
print("=" * 60)

headers = {"Authorization": auth_header}
kb_payload = {"name": f"debug-kb-{uuid4().hex[:6]}"}
kb_resp = requests.post(f"{BASE_URL}/kb/create", headers=headers, json=kb_payload, timeout=30)
kb_data = kb_resp.json()
kb_id = kb_data["data"]["kb_id"]
print(f"KB created: {kb_id}")

# Step 3: Upload document
print("\n" + "=" * 60)
print("Step 3: Upload document")
print("=" * 60)

with open(TEST_FILE, "rb") as f:
    files = {"file": (TEST_FILE.name, f, "image/png")}
    data = {"kb_id": kb_id}
    upload_resp = requests.post(
        f"{BASE_URL}/document/upload",
        headers={"Authorization": auth_header},
        data=data,
        files=files,
        timeout=30,
    )

print(f"Upload status: {upload_resp.status_code}")
upload_data = upload_resp.json()
doc_id = upload_data["data"][0]["id"]
print(f"Document uploaded: {doc_id}")

# Step 4: Trigger parse
print("\n" + "=" * 60)
print("Step 4: Trigger parse")
print("=" * 60)

parse_payload = {"doc_ids": [doc_id], "run": "running"}
parse_resp = requests.post(
    f"{BASE_URL}/document/run",
    headers={**headers, "Content-Type": "application/json"},
    json=parse_payload,
    timeout=30,
)
print(f"Parse status: {parse_resp.status_code}")
print(f"Parse response: {parse_resp.json()}")

# Step 5: Check document status (THIS IS WHERE IT MIGHT GET STUCK)
print("\n" + "=" * 60)
print("Step 5: Wait for processing (max 60s)")
print("=" * 60)

start_time = time.time()
check_count = 0
max_checks = 12  # 12 * 5s = 60s

while check_count < max_checks:
    check_count += 1
    elapsed = int(time.time() - start_time)
    
    print(f"\n[Check #{check_count}] Elapsed: {elapsed}s")
    
    try:
        resp = requests.post(
            f"{BASE_URL}/document/infos",
            headers={**headers, "Content-Type": "application/json"},
            json={"doc_ids": [doc_id]},
            timeout=10,
        )
        
        print(f"  HTTP Status: {resp.status_code}")
        
        if resp.status_code == 200:
            data = resp.json()
            print(f"  API Code: {data.get('code')}")
            
            if data.get("code") == 0 and data.get("data"):
                doc = data["data"][0]
                run = str(doc.get("run", ""))
                progress = doc.get("progress", 0)
                chunk_num = doc.get("chunk_num", 0)
                
                print(f"  Run: {run}, Progress: {progress*100:.1f}%, Chunks: {chunk_num}")
                
                if run == "3" or (chunk_num > 0 and progress >= 1.0):
                    print(f"\n✓ Document processing COMPLETE!")
                    break
                elif run == "4":
                    print(f"\n✗ Document processing FAILED!")
                    print(f"  Message: {doc.get('progress_msg', 'Unknown error')}")
                    break
            else:
                print(f"  Unexpected response: {json.dumps(data, indent=2)[:200]}")
        else:
            print(f"  HTTP error: {resp.text[:200]}")
    
    except Exception as e:
        print(f"  Exception: {e}")
        import traceback
        traceback.print_exc()
    
    if check_count < max_checks:
        print(f"  Waiting 5s...")
        time.sleep(5)

if check_count >= max_checks:
    print(f"\n⚠ Timeout after {max_checks * 5}s")
else:
    print(f"\n✓ Check complete in {int(time.time() - start_time)}s")

print("\n" + "=" * 60)
print("Debug test complete")
print("=" * 60)







