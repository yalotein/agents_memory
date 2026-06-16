#!/usr/bin/env python3
"""
OpenRouter API Key 验证脚本
使用方法：
    python test_openrouter_key.py sk-or-v1-xxxx
    或
    export OPENROUTER_API_KEY=sk-or-v1-xxxx
    python test_openrouter_key.py
"""

import os
import sys
import json
import time
from typing import Optional

try:
    import requests
except ImportError:
    print("❌ 缺少 requests 库，正在安装...")
    os.system("pip install requests")
    import requests


def test_openrouter_key(api_key: Optional[str] = None) -> dict:
    """
    测试 OpenRouter API key 是否有效

    返回测试结果字典
    """
    # 获取 API key
    if not api_key:
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            return {
                "success": False,
                "error": "未找到 API key",
                "hint": "请通过参数传入或设置 OPENROUTER_API_KEY 环境变量"
            }

    # OpenRouter API 配置
    base_url = "https://openrouter.ai/api/v1"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://ragflow-test.local",
    }

    results = {
        "api_key": f"{api_key[:12]}...{api_key[-4:]}" if len(api_key) > 16 else "***",
        "tests": []
    }

    # 测试 1: 获取可用模型列表
    print("\n🔍 测试 1/3: 获取模型列表...")
    try:
        response = requests.get(
            f"{base_url}/models",
            headers=headers,
            timeout=10
        )

        if response.status_code == 200:
            models = response.json().get("data", [])
            results["tests"].append({
                "name": "获取模型列表",
                "status": "✅ 成功",
                "details": f"找到 {len(models)} 个可用模型"
            })
            print(f"   ✅ 成功！找到 {len(models)} 个可用模型")

            # 显示前 5 个免费/便宜的模型
            print("\n   📋 推荐模型（前5个）:")
            for model in models[:5]:
                model_id = model.get("id", "unknown")
                model_name = model.get("name", model_id)
                pricing = model.get("pricing", {})
                prompt_price = pricing.get("prompt", "N/A")
                print(f"      • {model_name}")
                print(f"        ID: {model_id}")
                print(f"        价格: {prompt_price}/1M tokens")
        elif response.status_code == 401:
            results["tests"].append({
                "name": "获取模型列表",
                "status": "❌ 失败",
                "error": "API key 无效或已过期"
            })
            print(f"   ❌ 失败！API key 无效或已过期")
            return {"success": False, "results": results}
        else:
            results["tests"].append({
                "name": "获取模型列表",
                "status": "❌ 失败",
                "error": f"HTTP {response.status_code}"
            })
            print(f"   ❌ 失败！HTTP {response.status_code}: {response.text[:100]}")
    except requests.exceptions.Timeout:
        results["tests"].append({
            "name": "获取模型列表",
            "status": "⚠️ 超时",
            "error": "请求超时，可能网络问题"
        })
        print("   ⚠️ 超时！可能网络问题")
    except Exception as e:
        results["tests"].append({
            "name": "获取模型列表",
            "status": "❌ 错误",
            "error": str(e)
        })
        print(f"   ❌ 错误: {e}")

    # 测试 2: 简单的聊天请求（使用免费模型）
    print("\n🔍 测试 2/3: 发送测试聊天请求...")
    try:
        # 使用一些常见的免费或便宜模型
        test_models = [
            "qwen/qwen-2-7b-instruct:free",
            "google/gemma-7b-it:free",
            "gryphe/mythomax-l2-13b:free",
            "meta-llama/llama-3-8b-instruct:free"
        ]

        # 尝试找到一个可用的免费模型
        model_found = False
        for model in test_models:
            print(f"   尝试模型: {model}...")

            chat_response = requests.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "messages": [
                        {"role": "user", "content": "Hi"}
                    ],
                    "max_tokens": 10
                },
                timeout=30
            )

            if chat_response.status_code == 200:
                result = chat_response.json()
                message = result.get("choices", [{}])[0].get("message", {}).get("content", "")
                usage = result.get("usage", {})

                results["tests"].append({
                    "name": "聊天请求测试",
                    "status": "✅ 成功",
                    "model": model,
                    "response": message[:50],
                    "tokens_used": usage.get("total_tokens", 0)
                })
                print(f"   ✅ 成功！模型: {model}")
                print(f"   响应: {message}")
                print(f"   使用 tokens: {usage.get('total_tokens', 0)}")
                model_found = True
                break
            elif chat_response.status_code == 401:
                print(f"   ❌ API key 认证失败")
                results["tests"].append({
                    "name": "聊天请求测试",
                    "status": "❌ 认证失败",
                    "error": "API key 无效"
                })
                return {"success": False, "results": results}
            else:
                print(f"   模型不可用 (HTTP {chat_response.status_code})，尝试下一个...")

        if not model_found:
            results["tests"].append({
                "name": "聊天请求测试",
                "status": "⚠️ 跳过",
                "error": "未找到可用的免费模型"
            })
            print("   ⚠️ 所有免费模型都不可用，但这不影响 API key 有效性")

    except requests.exceptions.Timeout:
        results["tests"].append({
            "name": "聊天请求测试",
            "status": "⚠️ 超时",
            "error": "请求超时"
        })
        print("   ⚠️ 超时！")
    except Exception as e:
        results["tests"].append({
            "name": "聊天请求测试",
            "status": "❌ 错误",
            "error": str(e)
        })
        print(f"   ❌ 错误: {e}")

    # 测试 3: 查询账户余额/额度（如果 API 支持）
    print("\n🔍 测试 3/3: 查询账户信息...")
    try:
        auth_response = requests.get(
            "https://openrouter.ai/api/v1/auth/key",
            headers=headers,
            timeout=10
        )

        if auth_response.status_code == 200:
            auth_data = auth_response.json()
            results["tests"].append({
                "name": "账户信息",
                "status": "✅ 成功",
                "data": auth_data
            })
            print(f"   ✅ 成功！")
            print(f"   数据: {json.dumps(auth_data, indent=2, ensure_ascii=False)}")
        else:
            results["tests"].append({
                "name": "账户信息",
                "status": "⚠️ 不可用",
                "error": f"HTTP {auth_response.status_code}"
            })
            print(f"   ⚠️ 端点返回 HTTP {auth_response.status_code}")

    except Exception as e:
        results["tests"].append({
            "name": "账户信息",
            "status": "⚠️ 跳过",
            "error": str(e)
        })
        print(f"   ⚠️ 无法查询账户信息: {e}")

    # 判断总体结果
    success_count = sum(1 for t in results["tests"] if "✅" in t.get("status", ""))
    results["success"] = success_count >= 1  # 至少一个测试成功即认为 key 有效

    return results


def main():
    """主函数"""
    print("=" * 60)
    print("🔑 OpenRouter API Key 验证工具")
    print("=" * 60)

    # 获取 API key
    api_key = None

    if len(sys.argv) > 1:
        api_key = sys.argv[1]
        print(f"\n📝 使用命令行传入的 API key")
    else:
        env_key = os.getenv("OPENROUTER_API_KEY")
        if env_key:
            api_key = env_key
            print(f"\n📝 使用环境变量 OPENROUTER_API_KEY")
        else:
            print("\n❌ 未找到 API key！")
            print("\n使用方法:")
            print("  python test_openrouter_key.py sk-or-v1-xxxx")
            print("  或")
            print("  export OPENROUTER_API_KEY=sk-or-v1-xxxx")
            print("  python test_openrouter_key.py")
            sys.exit(1)

    # 显示 API key（脱敏）
    masked_key = f"{api_key[:12]}...{api_key[-4:]}" if len(api_key) > 16 else "***"
    print(f"   Key: {masked_key}")

    # 运行测试
    print("\n" + "=" * 60)
    print("🚀 开始测试...")
    print("=" * 60)

    start_time = time.time()
    results = test_openrouter_key(api_key)
    elapsed_time = time.time() - start_time

    # 显示总结
    print("\n" + "=" * 60)
    print("📊 测试总结")
    print("=" * 60)

    for test in results.get("tests", []):
        status = test.get("status", "未知")
        name = test.get("name", "未知测试")
        print(f"\n{name}: {status}")
        if "error" in test:
            print(f"  错误: {test['error']}")
        if "details" in test:
            print(f"  详情: {test['details']}")

    print("\n" + "=" * 60)
    if results.get("success"):
        print("✅ API Key 有效！可以正常使用")
    else:
        print("❌ API Key 无效或存在问题")
    print("=" * 60)
    print(f"⏱️  测试耗时: {elapsed_time:.2f} 秒")
    print("=" * 60)


if __name__ == "__main__":
    main()
