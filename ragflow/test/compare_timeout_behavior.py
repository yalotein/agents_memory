#!/usr/bin/env python
"""
对比测试：为什么 embeddings.py 成功但 RAGFlow 超时？
"""

import os
import requests
import time
from openai import OpenAI

API_KEY = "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"
BASE_URL = "https://openrouter.ai/api/v1"
MODEL = "openai/text-embedding-3-small"

print("=" * 80)
print("对比测试：embeddings.py vs RAGFlow 的调用方式")
print("=" * 80)

# ========================================
# 方法1: 直接使用 requests（你的 embeddings.py 方式）
# ========================================
print("\n[方法1] 使用 requests（你的方式）")
print("-" * 80)

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

payload = {
    "model": MODEL,
    "input": "Test embedding with requests",
}

try:
    start = time.time()
    print(f"发送请求... (无超时限制)")
    
    response = requests.post(
        f"{BASE_URL}/embeddings",
        headers=headers,
        json=payload,
        # 注意：你的代码没有设置 timeout！
    )
    
    elapsed = time.time() - start
    print(f"✓ 响应时间: {elapsed:.2f}秒")
    print(f"✓ 状态码: {response.status_code}")
    
    if response.status_code == 200:
        data = response.json()
        embedding_dim = len(data["data"][0]["embedding"])
        print(f"✓ Embedding 维度: {embedding_dim}")
    
except Exception as e:
    print(f"✗ 错误: {e}")

# ========================================
# 方法2: 使用 OpenAI 客户端，不设置超时（默认行为）
# ========================================
print("\n[方法2] 使用 OpenAI 客户端（无超时）")
print("-" * 80)

try:
    start = time.time()
    print(f"发送请求... (OpenAI 客户端默认超时)")
    
    # 不设置 timeout，使用默认值
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    response = client.embeddings.create(
        model=MODEL,
        input="Test embedding with OpenAI client (no timeout)",
    )
    
    elapsed = time.time() - start
    print(f"✓ 响应时间: {elapsed:.2f}秒")
    print(f"✓ Embedding 维度: {len(response.data[0].embedding)}")
    
except Exception as e:
    print(f"✗ 错误: {e}")

# ========================================
# 方法3: 使用 OpenAI 客户端，设置超时（RAGFlow 的方式）
# ========================================
print("\n[方法3] 使用 OpenAI 客户端（设置超时=600秒，RAGFlow方式）")
print("-" * 80)

try:
    start = time.time()
    timeout_seconds = int(os.environ.get("LM_TIMEOUT_SECONDS", 600))
    print(f"发送请求... (超时={timeout_seconds}秒)")
    
    # 模拟 RAGFlow 的方式
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=timeout_seconds)
    response = client.embeddings.create(
        model=MODEL,
        input="Test embedding with OpenAI client (RAGFlow style)",
    )
    
    elapsed = time.time() - start
    print(f"✓ 响应时间: {elapsed:.2f}秒")
    print(f"✓ Embedding 维度: {len(response.data[0].embedding)}")
    
except Exception as e:
    print(f"✗ 错误: {e}")
    import traceback
    traceback.print_exc()

# ========================================
# 方法4: 使用 OpenAI 客户端，设置短超时（测试超时行为）
# ========================================
print("\n[方法4] 使用 OpenAI 客户端（设置超时=10秒，测试超时）")
print("-" * 80)

try:
    start = time.time()
    short_timeout = 10
    print(f"发送请求... (超时={short_timeout}秒)")
    
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=short_timeout)
    response = client.embeddings.create(
        model=MODEL,
        input="Test embedding with short timeout",
    )
    
    elapsed = time.time() - start
    print(f"✓ 响应时间: {elapsed:.2f}秒")
    print(f"✓ Embedding 维度: {len(response.data[0].embedding)}")
    
except Exception as e:
    elapsed = time.time() - start
    print(f"✗ 在 {elapsed:.2f}秒 后超时")
    print(f"✗ 错误: {e}")

print("\n" + "=" * 80)
print("总结")
print("=" * 80)
print("""
关键差异：

1. **你的 embeddings.py**: 
   - 使用 requests.post()
   - 没有设置 timeout 参数
   - 会一直等待直到服务器响应
   
2. **RAGFlow**:
   - 使用 OpenAI 客户端
   - 设置了 timeout=600 秒
   - 但 OpenRouter API 可能需要更长时间才响应
   
3. **可能的原因**:
   - OpenRouter API 当前响应很慢（>600秒）
   - 或者连接建立后长时间无数据传输
   - OpenAI SDK 的超时机制比 requests 更严格
""")






